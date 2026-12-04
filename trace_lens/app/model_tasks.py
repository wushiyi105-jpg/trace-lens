import hashlib
import json
import time
import uuid

from trace_lens.domain.errors import Conflict, DomainError, TaskHalt
from trace_lens.ports.contracts import ModelPort, SecretPort, Storage


def fingerprint(config):
    selected = {k: config.get(k, '') for k in ('base_url', 'model', 'cipher')}
    return hashlib.sha256(json.dumps(selected, sort_keys=True).encode()).hexdigest()


class Tasks:
    def __init__(self, store: Storage, secrets: SecretPort, model: ModelPort, service):
        self.store, self.secrets, self.model, self.service = store, secrets, model, service

    def preview(self, subject_id, goal, scope, task_id=''):
        subject = self.store.get(subject_id)
        if not subject or subject['kind'] != self.service.subject_kind:
            raise DomainError('选择可用的业务对象')
        goal = str(goal).strip()
        if not goal or len(goal) > 2000:
            raise DomainError('目标需要1—2000个字符')
        available = {x['id'] for x in self.service.catalog(subject)}
        chosen = list(dict.fromkeys(x for x in scope if x in available))
        if not chosen:
            raise DomainError('至少选择一项实际证据')
        if len(chosen) > 80:
            raise DomainError('每次最多确认80项证据，请缩小范围分批处理')
        self.service.evaluation_requests(subject, chosen)
        if task_id:
            existing = self.store.task(task_id)
            if (not existing or existing['subject_id'] != subject_id
                or existing['subject_revision'] != subject['revision']
                or existing['scope'] != chosen or existing['goal'] != goal
                or existing['status'] not in ('needs_confirmation','failed','paused')):
                raise Conflict('重新确认的任务、来源、范围或状态不一致')
        config = self.store.config()
        if not config.get('cipher'):
            raise DomainError('请先在模型设置保存你自己的地址、模型与Key')
        return self.store.create('confirmation', goal, {'subject_id': subject_id, 'revision': subject['revision'],
             'goal': goal, 'scope': chosen, 'fingerprint': fingerprint(config), 'used': False,
             'expires': time.time() + 900, 'task_id': task_id})

    def _call(self, task, owner, capability, context):
        latest = self.store.task(task['id'])
        subject = self.store.get(task['subject_id'])
        if not latest or latest['cancelled'] or latest['owner'] != owner:
            raise Conflict('任务已取消或执行者变化')
        if not subject or subject['revision'] != task['subject_revision']:
            self.store.stop(task['id'], owner, 'stale', '来源版本变化，请重新创建确认任务')
            raise TaskHalt('来源版本变化')
        config = self.store.config()  # one snapshot for both validation and request
        if fingerprint(config) != task['fingerprint']:
            self.store.stop(task['id'], owner, 'needs_confirmation', '模型配置变化，请重新确认目的地与范围')
            raise TaskHalt('模型配置变化')
        if not self.store.reserve(task['id'], owner, 8):
            raise Conflict('模型预算、截止时间或执行租约已到，不再发请求')
        resolved = {'base_url': config['base_url'], 'model': config['model'],
                    'key': self.secrets.decrypt(config['cipher'])}
        context = {**context, '_trace': {'task_id': task['id'], 'subject_id': task['subject_id'],
                                         'scope': task['scope']}}
        return self.model.call(capability, context, resolved)

    def run(self, task_id):
        owner = uuid.uuid4().hex
        if not self.store.acquire(task_id, owner):
            return
        task = self.store.task(task_id)
        cp = json.loads(json.dumps(task['checkpoint']))
        cp.setdefault('observations', [])
        cp.setdefault('evaluations', [])
        try:
            subject = self.store.at(task['subject_id'], task['subject_revision'])
            existing = self.store.get('result_' + task_id)
            if existing:
                self.store.finish(task_id, owner, existing['data'])
                return
            for index, request in enumerate(self.service.evaluation_requests(subject, task['scope'])):
                if len(cp['evaluations']) > index:
                    continue
                response = self._call(task, owner, 'evaluate', request)
                cp['evaluations'].append(self.service.score_evaluation(subject, request, response))
                self.store.checkpoint(task_id, owner, cp)
            catalog = [x for x in self.service.catalog(subject) if x['id'] in task['scope']]
            context = {'product': 'Trace Lens', 'goal': task['goal'], 'instruction': self.service.instruction,
                       'evidence': [{'id': x['id'], 'label': x['label']} for x in catalog],
                       'tools': self.service.tools, 'evaluations': cp['evaluations']}
            while len(cp['observations']) < 2 and not cp.get('planned_done'):
                index = len(cp['observations'])
                key = 'plan_' + str(index)
                if key not in cp:
                    cp[key] = self._call(task, owner, 'plan', {**context, 'observations': cp['observations']})
                    self.store.checkpoint(task_id, owner, cp)
                decision = cp[key]
                if decision['action'] == 'finish':
                    cp['planned_done'] = True
                    self.store.checkpoint(task_id, owner, cp)
                    break
                try:
                    result = self.service.execute(subject, task['scope'], decision['action'],
                                                  decision.get('args', {}), cp['evaluations'])
                    observation = {'tool': decision['action'], 'args': decision.get('args', {}), 'ok': True,
                                   'reason': decision.get('reason', ''), 'result': result}
                except (DomainError, KeyError, ValueError, TypeError) as exc:
                    observation = {'tool': decision['action'], 'args': decision.get('args', {}), 'ok': False,
                                   'error': str(exc), 'result': {'evidence_ids': []}}
                cp['observations'].append(observation)
                self.store.checkpoint(task_id, owner, cp)
            for capability in ('judge', 'explain', 'generate'):
                if capability not in cp:
                    cp[capability] = self._call(task, owner, capability,
                        {**context, 'observations': cp['observations'], 'judgment': cp.get('judge', {}),
                         'explanation': cp.get('explain', {})})
                    self.store.checkpoint(task_id, owner, cp)
            allowed = {ref for obs in cp['observations'] if obs['ok']
                       for ref in obs['result'].get('evidence_ids', [])}
            evidence = {x['id']: x for x in catalog}
            reports = {}
            for capability in ('judge', 'explain', 'generate'):
                raw = cp[capability]
                items = []
                for item in raw.get('items', [])[:30]:
                    if not isinstance(item, dict):
                        continue
                    refs = item.get('refs', []) if isinstance(item.get('refs', []), list) else []
                    valid = [ref for ref in refs if isinstance(ref, str) and ref in allowed and ref in evidence]
                    invalid = [str(ref) for ref in refs if ref not in valid]
                    items.append({'title': str(item.get('title', ''))[:240], 'body': str(item.get('body', ''))[:12000],
                                  'refs': valid, 'unverified': invalid, 'status': str(item.get('status', ''))[:40]})
                reports[capability] = {'summary': raw.get('summary', ''), 'items': items,
                                       'unknowns': raw.get('unknowns', [])[:20]}
            result = {'title': task['goal'], 'task_id': task_id, 'subject_id': task['subject_id'],
                      'subject_revision': task['subject_revision'], 'reports': reports, 'evidence': evidence,
                      'observations': cp['observations'], 'evaluations': cp['evaluations']}
            result = self.service.ground_result(subject, result)
            self.store.finish(task_id, owner, result)
        except TaskHalt:
            return
        except Exception as exc:
            self.store.stop(task_id, owner, 'failed', str(exc))

    def resume(self, task_id):
        task = self.store.task(task_id)
        if not task:
            raise DomainError('任务不存在')
        if fingerprint(self.store.config()) != task['fingerprint']:
            raise Conflict('模型配置变化，需重新确认')
        if not self.store.resume(task_id):
            raise Conflict('任务不可恢复：可能已结束、取消、预算耗尽或仍由其他执行者持有')


def export_result(record):
    data = record['data']
    lines = ['# ' + record['title'], '', '来源快照：' + data['subject_id'] + ' / revision ' + str(data['subject_revision']), '']
    for key, title in [('judge', '模型判断'), ('explain', '依据解释'), ('generate', '生成成果')]:
        report = data['reports'][key]
        lines += ['## ' + title, '', report['summary'], '']
        for item in report['items']:
            lines += ['### ' + item['title'], '', '- 状态：' + (item['status'] or 'unknown'),
                      '', item['body'], '']
            for ref in item['refs']:
                evidence = data['evidence'][ref]
                lines += ['- 依据 ' + ref + '：' + evidence['label']]
            for ref in item['unverified']:
                lines += ['- 待核实引用：' + ref]
        lines += ['- 未知项：' + str(x) for x in report['unknowns']]
    if data['evaluations']:
        lines += ['', '## 实际模型评测输出', '', json.dumps(data['evaluations'], ensure_ascii=False, indent=2)]
    return '\n'.join(lines)
