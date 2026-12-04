import csv
import io
import json

from trace_lens.domain.errors import DomainError
from trace_lens.domain.traces import analyze, compare, parse_trace, seed_trace
from trace_lens.ports.contracts import Storage


class Service:
    subject_kind = 'run'
    navigation = [('/app','运行台'),('/app/runs','轨迹库'),('/app/import','导入'),('/app/compare','运行对比')]
    assistant_title = '解释这次运行为什么卡住'
    default_goal = '定位失败、重试与未闭合事件，给出有事件依据的排障与回归步骤。'
    instruction = 'Analyze actual recorded events, durations and retry observations. Explain likely causes as hypotheses; never claim replay executed external tools. Generate an incident report and verification plan with event references.'
    help_text = '导入 events/spans 数组JSON或逐行事件JSONL；支持id、parent_id、name、kind、start_ms、duration_ms、status、error、usage。回放仅按记录重现事件，不重新调用原工具。父子关系不等于已证明因果关系。'
    tools = [{'name':'inspect_run','description':'读取时长、错误、重试和未闭合问题'},
             {'name':'read_event','description':'按事件id读取实际记录'},
             {'name':'retry_chain','description':'读取同名工具的实际尝试链'}]

    def __init__(self, store: Storage):
        self.store = store

    def subjects(self):
        return self.store.list('run')

    def create(self, title, text):
        data = parse_trace(text)
        data['analysis'] = analyze(data['events'])
        return self.store.create('run', title.strip()[:200] or 'Imported run', data)

    def seed(self):
        return self.create('Support agent · timeout and recovery', seed_trace())

    def catalog(self, subject):
        return [{'id': 'event-' + e['id'], 'label': e['name'] + ' · ' + e['status'],
                 'text': json.dumps(e, ensure_ascii=False, indent=2),
                 'source': subject['id'] + ' / SHA ' + subject['data']['source_sha256'] + ' / event ' + str(e['source_index'])}
                for e in subject['data']['events']]

    def default_scope(self, subject):
        events = subject['data']['events']
        chosen = [e for e in events if e['status'] == 'error']
        for event in events:
            if event not in chosen:
                chosen.append(event)
            if len(chosen) >= 40:
                break
        return ['event-' + e['id'] for e in chosen]

    def evaluation_requests(self, subject, scope):
        return []

    def score_evaluation(self, subject, request, response):
        return response

    def execute(self, subject, scope, name, args, evaluations):
        catalog = [x for x in self.catalog(subject) if x['id'] in scope]
        selected_ids = {x['id'][6:] for x in catalog}
        events = [e for e in subject['data']['events'] if e['id'] in selected_ids]
        if name == 'inspect_run':
            known_ids = {e['id'] for e in subject['data']['events']}
            return {'analysis': analyze(events, known_ids), 'evidence_ids': [x['id'] for x in catalog], 'events': events}
        if name == 'read_event':
            key = str(args.get('event_id', ''))
            event = next((e for e in events if e['id'] == key), None)
            if not event:
                raise DomainError('事件不存在或未在确认范围')
            return {'event': event, 'evidence_ids': ['event-' + key]}
        if name == 'retry_chain':
            term = str(args.get('name', ''))
            chain = [e for e in events if e['name'] == term]
            return {'events': chain, 'evidence_ids': ['event-' + e['id'] for e in chain]}
        raise DomainError('未登记的只读工具：' + name)

    def ground_result(self, subject, result):
        result['trace_findings'] = subject['data']['analysis']
        return result

    def compare(self, left, right):
        return compare(left['data']['events'], right['data']['events'])

    def export(self, run, kind):
        if kind == 'json':
            return json.dumps(run, ensure_ascii=False, indent=2), 'application/json', '.json'
        lines = ['# ' + run['title'], '', '源SHA: ' + run['data']['source_sha256'], '',
                 '## 排障项（记录层事实）', '']
        for x in run['data']['analysis']['issues']:
            lines.append(f"- {x['event_id']} / {x['code']}: {x['message']}")
        lines += ['', '回放是只读事件重现，不执行原工具；推断根因需进一步验证。']
        return '\n'.join(lines), 'text/markdown', '.md'

    def compare_csv(self, rows):
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(['kind','name','occurrence','change','left_ms','right_ms','delta_ms'])
        for r in rows:
            writer.writerow([r['kind'],r['name'],r['occurrence'],r['change'],
                             r['left']['duration_ms'] if r['left'] else '',
                             r['right']['duration_ms'] if r['right'] else '',r['delta_ms']])
        return '\ufeff' + out.getvalue()
