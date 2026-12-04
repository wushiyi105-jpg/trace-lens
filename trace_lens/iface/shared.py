import json
from pathlib import Path
from urllib.parse import urlparse

from alembic import command
from alembic.config import Config
from fastapi import BackgroundTasks, FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from trace_lens.adapters.db import SqlStore
from trace_lens.adapters.model import HttpModel
from trace_lens.adapters.secrets import SecretBox
from trace_lens.app.model_tasks import Tasks, export_result, fingerprint
from trace_lens.config import Settings
from trace_lens.domain.errors import Conflict, DomainError

ROOT = Path(__file__).resolve().parents[1]


class Workspace:
    def __init__(self, settings, service_type, model=None):
        self.settings = settings
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        url = settings.db_url or 'sqlite:///' + (settings.data_dir / 'trace-lens.db').as_posix()
        cfg = Config()
        cfg.set_main_option('script_location', str(ROOT / 'migrations'))
        cfg.set_main_option('sqlalchemy.url', url.replace('%', '%%'))
        command.upgrade(cfg, 'head')
        self.store = SqlStore(url)
        self.secrets = SecretBox(settings.data_dir)
        self.service = service_type(self.store)
        self.model = model or HttpModel()
        self.tasks = Tasks(self.store, self.secrets, self.model, self.service)
        self.templates = Jinja2Templates(directory=str(ROOT / 'templates'))
        self.templates.env.filters['pretty'] = lambda value: json.dumps(value, ensure_ascii=False, indent=2)

    def profile(self):
        return self.store.get('profile') or self.store.create('profile', '本机个人设置',
                 {'name': '本机用户', 'export_format': 'markdown'}, 'profile')

    def render(self, request, name, status=200, **data):
        context = {'brand': 'Trace Lens', 'slug': 'trace-lens', 'theme': 'trace',
                   'author': '小米', 'phone': '17612850106', 'profile': self.profile(),
                   'navigation': self.service.navigation, 'config': self.store.config(),
                   'service': self.service}
        context.update(data)
        return self.templates.TemplateResponse(request=request, name=name, context=context, status_code=status)


def build_workspace(service_type, settings=None, model=None):
    ctx = Workspace(settings or Settings.env(), service_type, model)
    app = FastAPI(title='Trace Lens', version='0.1.0')
    app.state.workspace = ctx
    app.mount('/static', StaticFiles(directory=str(ROOT / 'static')), name='static')

    @app.exception_handler(DomainError)
    async def domain_error(request: Request, exc: DomainError):
        safe = {}
        if request.method == 'POST':
            try:
                form = await request.form()
                safe = {k: str(v)[:50000] for k, v in form.items()
                        if not any(x in k.lower() for x in ['key', 'password', 'secret', 'token'])}
            except Exception:
                pass
        return ctx.render(request, 'error.html', 409 if isinstance(exc, Conflict) else 422,
                          error=str(exc), saved_input=safe)

    @app.exception_handler(ValueError)
    def input_error(request: Request, _exc):
        return ctx.render(request, 'error.html', 422, error='输入值或格式无效，未完成本次保存', saved_input={})

    @app.exception_handler(404)
    def missing(request: Request, _exc):
        return ctx.render(request, 'error.html', 404, error='该对象或页面不存在', saved_input={})

    @app.get('/health')
    def health():
        return {'status': 'ok', 'product': 'Trace Lens'}

    @app.get('/app/me', response_class=HTMLResponse)
    def profile(request: Request):
        return ctx.render(request, 'profile.html', recent=ctx.store.list('result')[:5])

    @app.post('/app/me')
    async def profile_save(request: Request):
        form = await request.form()
        old = ctx.profile()
        value = {'name': str(form.get('name', '')).strip()[:100] or '本机用户',
                 'export_format': str(form.get('export_format', 'markdown'))}
        if value['export_format'] not in ('markdown', 'json'):
            raise DomainError('导出偏好无效')
        ctx.store.update('profile', int(form.get('revision', 0)), value, old['title'])
        return RedirectResponse('/app/me', 303)

    @app.get('/app/settings', response_class=HTMLResponse)
    def settings_page(request: Request):
        return ctx.render(request, 'settings.html', data_dir=str(ctx.settings.data_dir))

    @app.get('/app/settings/ai', response_class=HTMLResponse)
    def ai_settings(request: Request):
        return ctx.render(request, 'ai_settings.html', notice=request.query_params.get('notice', ''))

    @app.post('/app/settings/ai')
    async def ai_save(request: Request):
        form = await request.form()
        base_url = str(form.get('base_url', '')).strip().rstrip('/')
        target = urlparse(base_url)
        name = str(form.get('model', '')).strip()
        if target.scheme not in ('http', 'https') or not target.hostname or target.username or target.query:
            raise DomainError('模型地址需为明确的HTTP(S)地址，不含凭据或查询串')
        if not name or len(name) > 150:
            raise DomainError('请填写有效模型名')
        key = str(form.get('api_key', '')).strip()
        old = ctx.store.config()
        cipher = ctx.secrets.encrypt(key) if key else old.get('cipher', '')
        if not cipher:
            raise DomainError('首次保存需要填写你自己的API Key')
        ctx.store.save_config({'base_url': base_url, 'model': name, 'cipher': cipher,
                              'hint': '••••' + key[-4:] if key else old.get('hint', ''), 'verified': False})
        return RedirectResponse('/app/settings/ai?notice=saved', 303)

    @app.post('/app/settings/ai/delete')
    def ai_delete():
        ctx.store.save_config({})
        return RedirectResponse('/app/settings/ai?notice=deleted', 303)

    @app.post('/app/settings/ai/test')
    def ai_test(request: Request):
        conf = ctx.store.config()
        if not conf.get('cipher'):
            raise DomainError('尚未配置模型')
        ctx.model.call('plan', {'goal': '主动连接测试，不含业务资料', 'tools': []},
                       {'base_url': conf['base_url'], 'model': conf['model'],
                        'key': ctx.secrets.decrypt(conf['cipher'])})
        ctx.store.save_config({**conf, 'verified': True})
        return ctx.render(request, 'ai_settings.html', notice='模型协议连接成功，未作真实业务质量认证')

    @app.get('/app/assistant', response_class=HTMLResponse)
    def assistant(request: Request, subject_id: str = ''):
        subjects = ctx.service.subjects()
        subject = ctx.store.get(subject_id) if subject_id else (subjects[0] if subjects else None)
        if subject and subject['kind'] != ctx.service.subject_kind:
            subject = None
        return ctx.render(request, 'assistant.html', subjects=subjects, subject=subject,
                          catalog=ctx.service.catalog(subject) if subject else [],
                          default_scope=(ctx.service.default_scope(subject) if hasattr(ctx.service, 'default_scope')
                                         else [x['id'] for x in ctx.service.catalog(subject)[:40]]) if subject else [])

    @app.post('/app/assistant/preview', response_class=HTMLResponse)
    async def preview(request: Request):
        form = await request.form()
        confirmation = ctx.tasks.preview(str(form.get('subject_id', '')), str(form.get('goal', '')),
                                         [str(x) for x in form.getlist('scope')])
        return confirmation_page(request, confirmation)

    def confirmation_page(request, confirmation):
        data = confirmation['data']
        subject = ctx.store.at(data['subject_id'], data['revision'])
        selected = [x for x in ctx.service.catalog(subject) if x['id'] in data['scope']]
        return ctx.render(request, 'confirmation.html', confirmation=confirmation, selected=selected,
                          evaluation_requests=ctx.service.evaluation_requests(subject, data['scope']))

    @app.get('/app/assistant/confirm/{token}', response_class=HTMLResponse)
    def confirmation_view(request: Request, token: str):
        confirmation = ctx.store.get(token)
        if not confirmation or confirmation['kind'] != 'confirmation' or confirmation['data'].get('used'):
            return ctx.render(request, 'error.html', 404, error='确认凭据不存在或已使用', saved_input={})
        return confirmation_page(request, confirmation)

    @app.post('/app/assistant/confirm/{token}')
    async def confirm(request: Request, token: str, background: BackgroundTasks):
        form = await request.form()
        if form.get('confirm_send') != 'yes':
            raise DomainError('请明确确认将发送的范围与目的地')
        conf = ctx.store.config()
        if str(form.get('fingerprint', '')) != fingerprint(conf):
            raise Conflict('确认页模型配置已过期，请重新预览')
        task_id = ctx.store.confirm(token, fingerprint(conf))
        background.add_task(ctx.tasks.run, task_id)
        return RedirectResponse('/app/tasks/' + task_id, 303)

    @app.get('/app/tasks', response_class=HTMLResponse)
    def tasks(request: Request):
        return ctx.render(request, 'tasks.html', tasks=ctx.store.tasks())

    @app.get('/app/tasks/{task_id}', response_class=HTMLResponse)
    def task_page(request: Request, task_id: str):
        task = ctx.store.task(task_id)
        if not task:
            return ctx.render(request, 'error.html', 404, error='任务不存在', saved_input={})
        return ctx.render(request, 'task.html', task=task,
                          changed=fingerprint(ctx.store.config()) != task['fingerprint'])

    @app.post('/app/tasks/{task_id}/resume')
    def resume(task_id: str, background: BackgroundTasks):
        ctx.tasks.resume(task_id)
        background.add_task(ctx.tasks.run, task_id)
        return RedirectResponse('/app/tasks/' + task_id, 303)

    @app.post('/app/tasks/{task_id}/cancel')
    def cancel(task_id: str):
        ctx.store.cancel(task_id)
        return RedirectResponse('/app/tasks/' + task_id, 303)

    @app.get('/app/tasks/{task_id}/reconfirm', response_class=HTMLResponse)
    def reconfirm(request: Request, task_id: str):
        task = ctx.store.task(task_id)
        if not task or task['status'] not in ('needs_confirmation', 'failed', 'paused'):
            raise Conflict('任务当前状态不支持重新确认')
        conf = ctx.tasks.preview(task['subject_id'], task['goal'], task['scope'], task_id=task_id)
        return confirmation_page(request, conf)

    @app.get('/app/results', response_class=HTMLResponse)
    def results(request: Request):
        return ctx.render(request, 'results.html', results=ctx.store.list('result'))

    @app.get('/app/results/{result_id}', response_class=HTMLResponse)
    def result_page(request: Request, result_id: str):
        record = ctx.store.get(result_id)
        if not record or record['kind'] != 'result':
            return ctx.render(request, 'error.html', 404, error='成果不存在', saved_input={})
        return ctx.render(request, 'result.html', record=record)

    @app.post('/app/results/{result_id}/save')
    async def result_save(request: Request, result_id: str):
        record = ctx.store.get(result_id)
        if not record or record['kind'] != 'result':
            raise DomainError('成果不存在')
        form = await request.form()
        data = json.loads(json.dumps(record['data']))
        old_items = data['reports']['generate']['items']
        keys = [str(x) for x in form.getlist('item_key')]
        if set(keys) != {str(i) for i in range(len(old_items))} or len(keys) != len(old_items):
            raise Conflict('章节标识缺失或重复，证据与待核实项没有被覆盖')
        titles, bodies = form.getlist('item_title'), form.getlist('item_body')
        if len(titles) != len(keys) or len(bodies) != len(keys):
            raise DomainError('编辑字段数量不匹配')
        data['reports']['generate']['items'] = [
            {**old_items[int(k)], 'title': str(titles[i])[:240], 'body': str(bodies[i])[:12000]}
            for i, k in enumerate(keys)]
        data['reports']['generate']['summary'] = str(form.get('summary', ''))[:12000]
        ctx.store.update(result_id, int(form.get('revision', 0)), data)
        return RedirectResponse('/app/results/' + result_id, 303)

    @app.get('/app/results/{result_id}/export')
    def result_export(result_id: str, format: str = 'markdown'):
        record = ctx.store.get(result_id)
        if not record or record['kind'] != 'result':
            raise DomainError('成果不存在')
        text = json.dumps(record, ensure_ascii=False, indent=2) if format == 'json' else export_result(record)
        return Response(text, media_type='application/json' if format == 'json' else 'text/markdown',
                        headers={'Content-Disposition': f'attachment; filename="{result_id}.{"json" if format == "json" else "md"}"'})

    @app.get('/app/results/{result_id}/evidence/{evidence_id}', response_class=HTMLResponse)
    def result_evidence(request: Request, result_id: str, evidence_id: str):
        record = ctx.store.get(result_id)
        evidence = record['data']['evidence'].get(evidence_id) if record and record['kind'] == 'result' else None
        if not evidence:
            return ctx.render(request, 'error.html', 404, error='证据不存在', saved_input={})
        return ctx.render(request, 'evidence.html', record=record, evidence=evidence)

    @app.get('/help', response_class=HTMLResponse)
    def help_page(request: Request):
        return ctx.render(request, 'help.html')

    return app, ctx
