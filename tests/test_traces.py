import json

import pytest

from trace_lens.domain.errors import DomainError
from trace_lens.domain.traces import analyze, compare, parse_trace, redact, seed_trace


def trace(rows):
    return json.dumps({'events': rows})


def test_parse_jsonl_and_iso_timezone():
    text = '\n'.join([
        json.dumps({'id': 'a', 'name': 'a', 'timestamp': '2026-12-04T00:00:00Z', 'duration_ms': 10}),
        json.dumps({'id': 'b', 'parent_id': 'a', 'name': 'b', 'timestamp': '2026-12-04T00:00:00.020Z', 'duration_ms': 5}),
    ])
    parsed = parse_trace(text)
    assert parsed['source_count'] == 2
    assert parsed['events'][0]['start_ms'] == 0
    assert parsed['events'][1]['start_ms'] == 20
    assert len(parsed['source_sha256']) == 64


def test_parse_rejects_duplicate_ids_and_bad_shapes():
    with pytest.raises(DomainError, match='事件id需唯一'):
        parse_trace(trace([{'id': 'a'}, {'id': 'a'}]))
    with pytest.raises(DomainError, match='每个事件必须是对象'):
        parse_trace(trace(['not an object']))
    with pytest.raises(DomainError, match='无法解析'):
        parse_trace('{bad')
    with pytest.raises(DomainError, match='空白'):
        parse_trace('   ')


def test_analyze_negative_unfinished_orphan_cycle_and_outside_scope():
    events = parse_trace(trace([
        {'id': 'root', 'name': 'root', 'start_ms': 0, 'duration_ms': 100},
        {'id': 'child', 'parent_id': 'outside', 'name': 'child', 'start_ms': 10, 'duration_ms': 20},
        {'id': 'neg', 'parent_id': 'root', 'name': 'neg', 'start_ms': 20, 'duration_ms': -1},
        {'id': 'open', 'parent_id': 'root', 'name': 'open', 'start_ms': 30},
        {'id': 'loop1', 'parent_id': 'loop2', 'name': 'loop1', 'start_ms': 40, 'duration_ms': 1},
        {'id': 'loop2', 'parent_id': 'loop1', 'name': 'loop2', 'start_ms': 41, 'duration_ms': 1},
    ]))['events']
    result = analyze(events, known_ids={'root', 'outside'})
    codes = {item['code'] for item in result['issues']}
    assert {'parent_outside_scope', 'negative_duration', 'unfinished', 'cycle'} <= codes
    assert result['errors'] == 0


def test_true_orphan_is_distinct_from_outside_scope():
    events = parse_trace(trace([
        {'id': 'root', 'name': 'root', 'start_ms': 0, 'duration_ms': 10},
        {'id': 'child', 'parent_id': 'missing', 'name': 'child', 'start_ms': 1, 'duration_ms': 2},
    ]))['events']
    result = analyze(events)
    assert {item['code'] for item in result['issues']} == {'orphan'}


def test_compare_matches_occurrence_and_delta():
    left = parse_trace(trace([
        {'id': 'a', 'name': 'search', 'kind': 'tool', 'start_ms': 0, 'duration_ms': 100},
        {'id': 'b', 'name': 'search', 'kind': 'tool', 'start_ms': 100, 'duration_ms': 200},
    ]))['events']
    right = parse_trace(trace([
        {'id': 'x', 'name': 'search', 'kind': 'tool', 'start_ms': 0, 'duration_ms': 50},
        {'id': 'y', 'name': 'draft', 'kind': 'model', 'start_ms': 50, 'duration_ms': 20},
    ]))['events']
    rows = compare(left, right)
    assert [row['change'] for row in rows] == ['added', 'matched', 'removed']
    assert rows[1]['delta_ms'] == -50
    assert rows[2]['left']['id'] == 'b'
    assert rows[0]['right']['id'] == 'y'


def test_seed_trace_is_deterministic_and_redacts_secrets():
    first = parse_trace(seed_trace())
    second = parse_trace(seed_trace())
    assert first['source_sha256'] == second['source_sha256']
    assert len(first['events']) == 6
    assert '[redacted]' in redact('Authorization: Bearer abc123')
    assert 'abc123' not in redact('Authorization: Bearer abc123')
