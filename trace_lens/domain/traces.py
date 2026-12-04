import hashlib
import json
import math
import re
from datetime import datetime, timezone

from trace_lens.domain.errors import DomainError


def number(value, default=0):
    try:
        result = float(value) if value is not None else float(default)
    except (TypeError, ValueError) as exc:
        raise DomainError('时间/用量字段必须是数字') from exc
    if not math.isfinite(result):
        raise DomainError('时间/用量不能是 NaN 或 Infinity')
    return result


def redact(value):
    text = str(value)[:3000]
    return re.sub(r'(?i)(bearer\s+|api[_-]?key[=: ]+|password[=: ]+|secret[=: ]+)[^\s,;]+', r'\1[redacted]', text)


def parse_trace(text):
    if not text.strip():
        raise DomainError('轨迹不能为空白')
    if len(text.encode()) > 2 * 1024 * 1024:
        raise DomainError('轨迹最大2MiB')
    try:
        raw = json.loads(text)
        rows = raw.get('events', raw.get('spans', [])) if isinstance(raw, dict) else raw
    except ValueError:
        try:
            rows = [json.loads(line) for line in text.splitlines() if line.strip()]
        except ValueError as exc:
            raise DomainError('无法解析轨迹JSON/JSONL') from exc
    if not isinstance(rows, list) or not rows or len(rows) > 1000:
        raise DomainError('轨迹需要1—1000个事件对象')
    events = []
    used = set()
    for index, r in enumerate(rows):
        if not isinstance(r, dict):
            raise DomainError('每个事件必须是对象')
        key = str(r.get('id', r.get('span_id', f'E{index+1:04d}')))
        if not re.fullmatch(r'[A-Za-z0-9_.:-]{1,80}', key) or key in used:
            raise DomainError('事件id需唯一，且只含英文字母/数字/_.:-')
        used.add(key)
        start = r.get('start_ms', r.get('timestamp', 0))
        if isinstance(start, str) and ('T' in start):
            try:
                parsed = datetime.fromisoformat(start.replace('Z', '+00:00'))
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                start = parsed.timestamp() * 1000
            except ValueError as exc:
                raise DomainError('ISO时间戳无效') from exc
        start = number(start)
        duration = r.get('duration_ms')
        if duration is None and r.get('end_ms') is not None:
            duration = number(r['end_ms']) - start
        duration = number(duration) if duration is not None else None
        usage = r.get('usage', {}) if isinstance(r.get('usage', {}), dict) else {}
        status = str(r.get('status', 'open' if duration is None else 'ok')).lower()
        status = 'error' if status in ('error', 'failed', 'failure', 'timeout') else status
        events.append({'id': key, 'parent': str(r.get('parent_id', r.get('parent_span_id', ''))),
                       'name': redact(r.get('name', r.get('tool', 'unnamed'))),
                       'kind': str(r.get('kind', r.get('type', 'step')))[:40],
                       'start_ms': start, 'duration_ms': duration, 'status': status,
                       'error': redact(r.get('error', '')), 'attempt': max(1, int(number(r.get('attempt', 1)))),
                       'input_tokens': max(0, int(number(usage.get('input_tokens', 0)))),
                       'output_tokens': max(0, int(number(usage.get('output_tokens', 0)))),
                       'source_index': index + 1})
    origin = min(e['start_ms'] for e in events)
    for e in events:
        e['start_ms'] = round(e['start_ms'] - origin, 3)
    events.sort(key=lambda e: (e['start_ms'], e['source_index']))
    return {'events': events, 'source_sha256': hashlib.sha256(text.encode()).hexdigest(),
            'source_count': len(rows)}


def analyze(events, known_ids=None):
    ids = {e['id']: e for e in events}
    known_ids = set(known_ids or ids)
    issues = []
    cycle_nodes = set()
    for e in events:
        seen = []
        current = e['id']
        while current in ids:
            if current in seen:
                cycle_nodes.update(seen[seen.index(current):])
                break
            seen.append(current)
            current = ids[current]['parent']
    for e in events:
        if e['parent'] and e['parent'] not in ids:
            if e['parent'] in known_ids:
                issues.append({'event_id': e['id'], 'code': 'parent_outside_scope',
                               'message': '父事件不在本次确认范围，但存在于原始轨迹；不能据此判为缺父'})
            else:
                issues.append({'event_id': e['id'], 'code': 'orphan', 'message': '父事件不存在，无法证明完整调用关系'})
        if e['id'] in cycle_nodes:
            issues.append({'event_id': e['id'], 'code': 'cycle', 'message': '父子关系存在环，未据此推断执行链'})
        if e['duration_ms'] is None:
            issues.append({'event_id': e['id'], 'code': 'unfinished', 'message': '没有结束/时长，事件未闭合'})
        elif e['duration_ms'] < 0:
            issues.append({'event_id': e['id'], 'code': 'negative_duration', 'message': '时长为负，计时数据无效'})
        if e['status'] == 'error':
            issues.append({'event_id': e['id'], 'code': 'error', 'message': e['error'] or '记录标记执行失败'})
        p = ids.get(e['parent'])
        if p and p['duration_ms'] is not None and e['duration_ms'] is not None:
            if e['start_ms'] < p['start_ms'] or e['start_ms'] + e['duration_ms'] > p['start_ms'] + p['duration_ms']:
                issues.append({'event_id': e['id'], 'code': 'outside_parent', 'message': '子事件超出父事件计时范围'})
    wall = max((e['start_ms'] + max(0, e['duration_ms'] or 0) for e in events), default=0)
    slow = sorted((e for e in events if e['duration_ms'] is not None), key=lambda e: -(e['duration_ms'] or 0))[:5]
    return {'issues': issues, 'wall_ms': wall, 'errors': sum(e['status'] == 'error' for e in events),
            'tokens': sum(e['input_tokens'] + e['output_tokens'] for e in events), 'slowest': slow,
            'retries': sum(e['attempt'] > 1 for e in events)}


def compare(left, right):
    def index(events):
        counts, values = {}, {}
        for e in events:
            key = (e['kind'], e['name'])
            counts[key] = counts.get(key, 0) + 1
            values[(*key, counts[key])] = e
        return values
    a, b = index(left), index(right)
    result = []
    for key in sorted(set(a) | set(b)):
        old, new = a.get(key), b.get(key)
        delta = (new['duration_ms'] - old['duration_ms']) if old and new and old['duration_ms'] is not None and new['duration_ms'] is not None else None
        result.append({'name': key[1], 'kind': key[0], 'occurrence': key[2], 'left': old, 'right': new,
                       'delta_ms': delta, 'change': 'added' if not old else 'removed' if not new else 'matched'})
    return result


def seed_trace():
    return json.dumps({'events': [
        {'id':'root','name':'answer customer request','kind':'agent','start_ms':0,'duration_ms':3600},
        {'id':'plan','parent_id':'root','name':'plan response','kind':'model','start_ms':50,'duration_ms':400,'usage':{'input_tokens':250,'output_tokens':60}},
        {'id':'search1','parent_id':'root','name':'search policy','kind':'tool','start_ms':500,'duration_ms':1200,'status':'error','error':'upstream timeout','attempt':1},
        {'id':'search2','parent_id':'root','name':'search policy','kind':'tool','start_ms':1750,'duration_ms':1000,'status':'ok','attempt':2},
        {'id':'draft','parent_id':'root','name':'draft answer','kind':'model','start_ms':2800,'duration_ms':700,'usage':{'input_tokens':800,'output_tokens':160}},
        {'id':'save','parent_id':'missing','name':'save evidence','kind':'tool','start_ms':3550,'duration_ms':None,'status':'open'}
    ]}, ensure_ascii=False, indent=2)
