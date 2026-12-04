import json
import os
import shutil
from pathlib import Path

from trace_lens.app.model_tasks import fingerprint
from trace_lens.app.service import Service
from trace_lens.config import Settings
from trace_lens.domain.traces import seed_trace
from trace_lens.iface.shared import Workspace

ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = Path(os.environ.get('TRACE_LENS_ARTIFACTS', ROOT / 'artifacts')).resolve()


def main():
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    (ARTIFACTS / 'trace-lens.db').unlink(missing_ok=True)
    (ARTIFACTS / 'master.key').unlink(missing_ok=True)
    shutil.rmtree(ARTIFACTS / 'ui', ignore_errors=True)

    ws = Workspace(Settings(ARTIFACTS, ''), Service)
    ws.store.save_config({
        'base_url': 'http://127.0.0.1:8766/v1',
        'model': 'mock-review',
        'cipher': ws.secrets.encrypt('sk-mock-trace-lens'),
        'hint': '••••lens',
        'verified': False,
    })

    first = ws.service.create('Support agent · timeout and recovery', seed_trace())
    second_text = (ROOT / 'examples' / 'support-run-recovered.json').read_text(encoding='utf-8')
    second = ws.service.create('Support agent · recovered', second_text)

    scope = [item['id'] for item in ws.service.catalog(first)]
    confirmation = ws.tasks.preview(first['id'], '定位失败、重试与未闭合事件，给出有事件依据的排障与回归步骤。', scope)
    task_id = ws.store.confirm(confirmation['id'], fingerprint(ws.store.config()))
    ws.tasks.run(task_id)
    task = ws.store.task(task_id)
    if task['status'] != 'done':
        raise SystemExit('task failed: ' + task['error'])
    result = ws.store.get(task['result_id'])

    pending = ws.tasks.preview(
        second['id'],
        '比较恢复后的运行，确认重试是否消失，并列出仍需核实的点。',
        [item['id'] for item in ws.service.catalog(second)][:3],
    )

    payload = {
        'run_id': first['id'],
        'second_run_id': second['id'],
        'confirmation_id': pending['id'],
        'task_id': task_id,
        'task_status': task['status'],
        'result_id': result['id'],
        'model_calls': task['calls'],
        'result_revision': result['revision'],
        'events': len(first['data']['events']),
        'issues': len(first['data']['analysis']['issues']),
    }
    (ARTIFACTS / 'demo.json').write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(payload, ensure_ascii=False))


if __name__ == '__main__':
    main()
