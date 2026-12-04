"""Real browser E2E for Trace Lens against the production HttpModel path."""
import json
import os
import sqlite3
from pathlib import Path

from playwright.sync_api import sync_playwright

from trace_lens.domain.traces import seed_trace

ROOT = Path(__file__).resolve().parents[1]
BASE = os.environ.get('TRACE_LENS_BASE', 'http://127.0.0.1:8043').rstrip('/')
DB = Path(os.environ.get('TRACE_LENS_DB', ROOT / 'artifacts' / 'trace-lens.db'))
REQUESTS = Path(os.environ.get('MOCK_REQUESTS', ROOT / 'artifacts' / 'mock-requests.jsonl'))
ARTIFACTS = Path(os.environ.get('TRACE_LENS_ARTIFACTS', ROOT / 'artifacts')).resolve()


def calls():
    import urllib.request
    with urllib.request.urlopen(BASE.replace(':8043', ':8766') + '/health', timeout=10) as response:
        return json.load(response)['calls']


def record(key):
    with sqlite3.connect(DB) as conn:
        row = conn.execute('select data from records where id=?', (key,)).fetchone()
    return json.loads(row[0]) if row else None


def task_row(key):
    with sqlite3.connect(DB) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute('select * from tasks where id=?', (key,)).fetchone()
    return dict(row) if row else None


def request_log():
    return [json.loads(line) for line in REQUESTS.read_text(encoding='utf-8').splitlines() if line.strip()]


def import_run(page, title, text):
    page.goto(BASE + '/app/import', wait_until='networkidle')
    page.fill('input[name=title]', title)
    page.fill('textarea[name=events]', text)
    page.click('button:has-text("解析并保存轨迹")')
    page.wait_for_load_state('networkidle')
    run_id = page.url.rstrip('/').split('/')[-1]
    assert run_id.startswith('run_')
    return run_id


def main():
    ARTIFACTS.mkdir(exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context(viewport={'width': 1280, 'height': 900}, accept_downloads=True)
        page = context.new_page()
        baseline = calls()
        page.goto(BASE + '/app/settings/ai', wait_until='networkidle')
        page.fill('input[name=base_url]', 'http://127.0.0.1:8766/v1')
        page.fill('input[name=model]', 'mock-model')
        page.fill('input[name=api_key]', 'sk-e2e-trace')
        page.click('button:has-text("加密保存")')
        page.wait_for_load_state('networkidle')
        assert calls() == baseline, 'saving model settings must not call the model'

        first = import_run(page, 'E2E timeout and recovery', seed_trace())
        first_page = page.content()
        assert 'search policy' in first_page and 'upstream timeout' in first_page
        assert '父事件不存在' in first_page
        assert '没有结束/时长' in first_page

        second_text = (ROOT / 'examples' / 'support-run-recovered.json').read_text(encoding='utf-8')
        second = import_run(page, 'E2E recovered run', second_text)
        assert 'search policy' in page.content()

        page.goto(BASE + f'/app/compare?left={first}&right={second}', wait_until='networkidle')
        assert 'search policy' in page.content()
        with page.expect_download() as compare_info:
            page.click('a[href*="format=csv"]')
        compare_csv = Path(compare_info.value.path()).read_text(encoding='utf-8')
        assert 'search policy' in compare_csv and 'matched' in compare_csv

        page.goto(BASE + f'/app/assistant?subject_id={first}', wait_until='networkidle')
        page.fill('textarea[name=goal]', '定位失败、重试与未闭合事件，给出有事件依据的排障与回归步骤。')
        assert page.locator('input[name=scope]:checked').count() > 0
        page.click('button:has-text("预览将发送的内容")')
        page.wait_for_load_state('networkidle')
        confirmation_id = page.get_attribute('form[action^="/app/assistant/confirm/"]', 'action').rstrip('/').split('/')[-1]
        assert confirmation_id.startswith('confirmation_')
        page.check('input[name=confirm_send]')
        page.click('button:has-text("确认并创建/恢复任务")')
        page.wait_for_load_state('networkidle')
        task_id = page.url.rstrip('/').split('/')[-1]
        assert task_id.startswith('task_')

        page.wait_for_selector('a[href^="/app/results/"]', timeout=90000)
        result_href = page.get_attribute('a[href^="/app/results/"]', 'href')
        result_id = result_href.rstrip('/').split('/')[-1]
        page.goto(BASE + result_href, wait_until='networkidle')
        assert 'needs_review' in page.content()

        page.fill('textarea[name=summary]', 'E2E 编辑后的摘要')
        page.fill('textarea[name=item_body]', 'E2E 编辑后的正文：先核对超时与未闭合事件，再验证重试。')
        page.click('button:has-text("保存新修订")')
        page.wait_for_load_state('networkidle')
        page.reload(wait_until='networkidle')
        assert 'E2E 编辑后的正文' in page.content()

        with page.expect_download() as download_info:
            page.click(f'a[href="/app/results/{result_id}/export"]')
        markdown = Path(download_info.value.path()).read_text(encoding='utf-8')
        assert '- 状态：needs_review' in markdown
        assert 'E2E 编辑后的正文' in markdown

        response = page.request.get(BASE + f'/app/results/{result_id}/export?format=json')
        assert response.ok
        exported = response.json()
        assert exported['data']['reports']['generate']['items'][0]['status'] == 'needs_review'
        assert exported['data']['reports']['generate']['items'][0]['body'].startswith('E2E 编辑后的正文')

        task = task_row(task_id)
        confirmation = record(confirmation_id)
        assert task['status'] == 'done'
        assert confirmation['used'] is True
        assert confirmation['subject_id'] == first
        scope = task['scope'] if isinstance(task['scope'], list) else json.loads(task['scope'])
        entries = [item for item in request_log() if item['headers'].get('x-trace-lens-task') == task_id]
        assert entries, 'no model request bound to the confirmed task'
        assert all(item['headers'].get('x-trace-lens-subject') == first for item in entries)
        assert all(item['headers'].get('x-trace-lens-scope') == ','.join(scope) for item in entries)
        if os.environ.get('GITHUB_SHA'):
            assert all(item['headers'].get('x-github-sha') == os.environ['GITHUB_SHA'] for item in entries)

        summary = {'first_run': first, 'second_run': second, 'confirmation_id': confirmation_id,
                   'task_id': task_id, 'result_id': result_id, 'task_status': task['status'],
                   'model_calls': len(entries), 'compare_csv_lines': len(compare_csv.splitlines()),
                   'github_sha': os.environ.get('GITHUB_SHA', ''),
                   'download': {'status': 'needs_review', 'edited': True, 'lines': len(markdown.splitlines())}}
        (ARTIFACTS / 'e2e-flow.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps(summary, ensure_ascii=False))
        context.close()
        browser.close()


if __name__ == '__main__':
    main()
