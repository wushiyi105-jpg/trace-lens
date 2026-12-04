import json

import pytest

from trace_lens.adapters.model import MockModel
from trace_lens.app.model_tasks import fingerprint
from trace_lens.app.service import Service
from trace_lens.config import Settings
from trace_lens.iface.shared import Workspace


@pytest.fixture()
def workspace(tmp_path):
    ws = Workspace(Settings(tmp_path, ''), Service, MockModel())
    ws.store.save_config({
        'base_url': 'http://127.0.0.1:9999/v1',
        'model': 'mock-review',
        'cipher': ws.secrets.encrypt('sk-test'),
        'hint': '••••test',
        'verified': False,
    })
    return ws


def seed_run(workspace, title='Support agent · timeout and recovery'):
    return workspace.service.seed() if title == 'Support agent · timeout and recovery' else workspace.service.create(
        title, json.dumps({'events': [
            {'id': 'root', 'name': 'root', 'start_ms': 0, 'duration_ms': 100},
            {'id': 'child', 'parent_id': 'root', 'name': 'child', 'start_ms': 10, 'duration_ms': 20},
        ]}))


def create_task(workspace, scope=None):
    run = seed_run(workspace)
    confirmation = workspace.tasks.preview(run['id'], '定位失败与未闭合事件', scope or ['event-root', 'event-search1'])
    task_id = workspace.store.confirm(confirmation['id'], fingerprint(workspace.store.config()))
    return run, task_id
