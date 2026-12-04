import pytest
from fastapi.testclient import TestClient

from trace_lens.app.model_tasks import export_result, fingerprint
from trace_lens.config import Settings
from trace_lens.domain.errors import Conflict
from trace_lens.iface.web import create_app


def create_task(workspace):
    run = workspace.service.seed()
    confirmation = workspace.tasks.preview(run['id'], '定位失败与未闭合事件', ['event-root', 'event-search1'])
    task_id = workspace.store.confirm(confirmation['id'], fingerprint(workspace.store.config()))
    return run, task_id


def test_task_runs_four_capabilities_and_writes_result(workspace):
    run = workspace.service.seed()
    confirmation = workspace.tasks.preview(run['id'], '定位失败与未闭合事件', ['event-root', 'event-search1'])
    task_id = workspace.store.confirm(confirmation['id'], fingerprint(workspace.store.config()))
    workspace.tasks.run(task_id)

    task = workspace.store.task(task_id)
    assert task['status'] == 'done'
    assert task['calls'] == 5
    result = workspace.store.get(task['result_id'])
    assert result['kind'] == 'result'
    assert result['data']['reports']['judge']['items'][0]['refs'] == ['event-root', 'event-search1']
    assert result['data']['evaluations'] == []
    assert len(result['data']['evidence']) == 2
    text = export_result(result)
    assert text.count('- 状态：') == sum(len(report['items']) for report in result['data']['reports'].values())


def test_config_change_pauses_before_next_model_call(workspace):
    run = workspace.service.seed()
    confirmation = workspace.tasks.preview(run['id'], '定位问题', ['event-root'])
    task_id = workspace.store.confirm(confirmation['id'], fingerprint(workspace.store.config()))
    workspace.store.save_config({
        'base_url': 'http://127.0.0.1:9998/v1',
        'model': 'another-model',
        'cipher': workspace.secrets.encrypt('sk-other'),
        'hint': '••••ther',
        'verified': False,
    })

    workspace.tasks.run(task_id)

    task = workspace.store.task(task_id)
    assert task['status'] == 'needs_confirmation'
    assert '配置变化' in task['error']
    assert task['calls'] == 0


def test_cancel_prevents_late_result(workspace):
    _, task_id = create_task(workspace)
    workspace.store.cancel(task_id)
    workspace.tasks.run(task_id)
    task = workspace.store.task(task_id)
    assert task['status'] == 'cancelled'
    assert task['cancelled'] is True


def test_budget_and_lease_are_bounded(workspace):
    _, task_id = create_task(workspace)
    assert workspace.store.acquire(task_id, 'owner-1') is True
    for _ in range(8):
        assert workspace.store.reserve(task_id, 'owner-1', 8) is True
    assert workspace.store.reserve(task_id, 'owner-1', 8) is False


def test_confirmation_rejects_changed_config(workspace):
    run = workspace.service.seed()
    confirmation = workspace.tasks.preview(run['id'], '定位问题', ['event-root'])
    old = workspace.store.config()
    workspace.store.save_config({**old, 'model': 'changed'})
    with pytest.raises(Conflict):
        workspace.store.confirm(confirmation['id'], fingerprint(workspace.store.config()))


def test_result_edit_keeps_refs_and_rejects_missing_keys(tmp_path):
    settings = Settings(tmp_path, '')
    app = create_app(settings=settings)
    store = app.state.workspace.store
    result = {
        'title': 'incident report',
        'subject_id': 'run-x',
        'subject_revision': 1,
        'reports': {
            'judge': {'summary': 'judge', 'items': [], 'unknowns': []},
            'explain': {'summary': 'explain', 'items': [], 'unknowns': []},
            'generate': {'summary': 'summary', 'items': [{
                'title': 'old title', 'body': 'old body', 'refs': ['event-root'],
                'unverified': ['event-missing'], 'status': 'needs_review',
            }], 'unknowns': []},
        },
        'evidence': {'event-root': {'id': 'event-root', 'label': 'root', 'text': '{}'}},
        'observations': [],
        'evaluations': [],
        'trace_findings': {'issues': []},
    }
    record = store.create('result', 'incident report', result)
    with TestClient(app) as client:
        page = client.get('/app/results/' + record['id'])
        assert page.status_code == 200
        saved = client.post('/app/results/' + record['id'] + '/save', data={
            'revision': record['revision'], 'summary': 'new summary', 'item_key': '0',
            'item_title': 'new title', 'item_body': 'new body',
        })
        assert saved.status_code == 200
        updated = store.get(record['id'])
        assert updated['revision'] == 2
        item = updated['data']['reports']['generate']['items'][0]
        assert item['title'] == 'new title'
        assert item['refs'] == ['event-root']
        assert item['unverified'] == ['event-missing']
        assert client.get('/app/results/' + record['id'] + '/export').status_code == 200
        assert client.get('/app/results/' + record['id'] + '/export?format=json').status_code == 200
        bad = client.post('/app/results/' + record['id'] + '/save', data={
            'revision': updated['revision'], 'summary': 'x', 'item_title': 'x', 'item_body': 'x',
        })
        assert bad.status_code == 409


def test_result_save_does_not_drop_unknown_sections(tmp_path):
    settings = Settings(tmp_path, '')
    app = create_app(settings=settings)
    store = app.state.workspace.store
    record = store.create('result', 'empty', {
        'title': 'empty', 'subject_id': 'r', 'subject_revision': 1,
        'reports': {k: {'summary': '', 'items': [], 'unknowns': []} for k in ('judge', 'explain', 'generate')},
        'evidence': {}, 'observations': [], 'evaluations': [], 'trace_findings': {'issues': []},
    })
    client = TestClient(app)
    response = client.post('/app/results/' + record['id'] + '/save', data={
        'revision': record['revision'], 'summary': 's', 'item_key': '0', 'item_title': 't', 'item_body': 'b',
    })
    assert response.status_code == 409
    assert store.get(record['id'])['revision'] == 1
