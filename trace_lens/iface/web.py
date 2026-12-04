from fastapi import Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from trace_lens.app.service import Service
from trace_lens.domain.errors import DomainError
from trace_lens.iface.shared import build_workspace


def create_app(settings=None, model=None):
    app, ctx = build_workspace(Service, settings, model)

    def get_run(key):
        run = ctx.store.get(key)
        if not run or run['kind'] != 'run':
            raise DomainError('运行轨迹不存在')
        return run

    @app.get('/', response_class=HTMLResponse)
    def landing(request: Request):
        return ctx.render(request, 'landing.html', runs=ctx.service.subjects())

    @app.get('/app', response_class=HTMLResponse)
    def dashboard(request: Request):
        runs = ctx.service.subjects()
        return ctx.render(request, 'dashboard.html', runs=runs,
                          errors=sum(r['data']['analysis']['errors'] for r in runs),
                          issues=sum(len(r['data']['analysis']['issues']) for r in runs))

    @app.get('/app/runs', response_class=HTMLResponse)
    def runs(request: Request, q: str = ''):
        return ctx.render(request, 'runs.html', runs=[r for r in ctx.service.subjects() if q.casefold() in r['title'].casefold()], q=q)

    @app.get('/app/import', response_class=HTMLResponse)
    def importer(request: Request):
        return ctx.render(request, 'import.html')

    @app.post('/app/import')
    async def import_run(request: Request):
        form = await request.form()
        text = str(form.get('events', ''))
        file = form.get('file')
        if file and getattr(file, 'filename', ''):
            raw = await file.read(2 * 1024 * 1024 + 1)
            try:
                text = raw.decode('utf-8-sig')
            except UnicodeError as exc:
                raise DomainError('文件需要UTF-8 JSON/JSONL') from exc
        run = ctx.service.create(str(form.get('title', '')), text)
        return RedirectResponse('/app/runs/' + run['id'], 303)

    @app.post('/app/seed')
    def seed():
        run = ctx.service.seed()
        return RedirectResponse('/app/runs/' + run['id'], 303)

    @app.get('/app/runs/{key}', response_class=HTMLResponse)
    def run_detail(request: Request, key: str, event: str = ''):
        run = get_run(key)
        events = run['data']['events']
        selected = next((e for e in events if e['id'] == event), events[0])
        wall = max(1, run['data']['analysis']['wall_ms'])
        bars = [{**e, 'left': max(0, e['start_ms']) / wall * 100,
                 'width': max(0.8, max(0, e['duration_ms'] or 0) / wall * 100)} for e in events]
        return ctx.render(request, 'run.html', run=run, events=events, bars=bars, selected=selected,
                          findings=[x for x in run['data']['analysis']['issues'] if x['event_id'] == selected['id']])

    @app.get('/app/runs/{key}/replay', response_class=HTMLResponse)
    def replay(request: Request, key: str):
        return ctx.render(request, 'replay.html', run=get_run(key))

    @app.get('/app/runs/{key}/export')
    def export_run(key: str, format: str = 'markdown'):
        body, media, ext = ctx.service.export(get_run(key), format)
        return Response(body, media_type=media, headers={'Content-Disposition': f'attachment; filename="{key}{ext}"'})

    @app.get('/app/compare', response_class=HTMLResponse)
    def comparison(request: Request, left: str = '', right: str = '', format: str = ''):
        runs = ctx.service.subjects()
        a = get_run(left) if left else (runs[0] if runs else None)
        b = get_run(right) if right else (runs[1] if len(runs) > 1 else a)
        rows = ctx.service.compare(a, b) if a and b else []
        if format == 'csv':
            return Response(ctx.service.compare_csv(rows), media_type='text/csv',
                            headers={'Content-Disposition': 'attachment; filename="run-comparison.csv"'})
        return ctx.render(request, 'compare.html', runs=runs, left=a, right=b, rows=rows)

    return app
