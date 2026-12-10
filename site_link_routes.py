"""Super-admin site link editing, using the existing CSRF and audit policy."""
from contextlib import closing

from fastapi import Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from admin_roles import audit
from site_links import Conflict, FLAGS, read_links, reorder, save_link, state, toggle

PATH = '/admin/settings/links'
SAVED = '사이트 링크 설정을 저장했습니다.'


def register(app, templates, connect_db, guard, csrf, flash):
    def render(request, name, **context):
        return templates.TemplateResponse(request=request, name='admin/' + name, context=context)

    @app.get(PATH)
    def listing(request: Request):
        if response := guard(request): return response
        with closing(connect_db()) as conn:
            links = read_links(conn)
        return render(request, 'site_links.html', links=links, order_states={'links': state(links)},
                      q='', next_orders={'links': len(links) + 1})

    def form_page(request, link_id=None):
        if response := guard(request): return response
        with closing(connect_db()) as conn:
            links = read_links(conn)
        item = next((r for r in links if r['id'] == link_id), None)
        if link_id is not None and not item: return HTMLResponse('링크를 찾을 수 없습니다.', 404)
        return render(request, 'site_link_form.html', link=item or dict(label='', url='', link_type='external',
                      show_header=True, show_footer=True, open_new_tab=True, is_active=True, sort_order=len(links)+1),
                      editing=link_id is not None, version=state(links)['version'], maximum=len(links)+(0 if item else 1))

    @app.get(PATH + '/new')
    def new(request: Request):
        return form_page(request)

    @app.get(PATH + '/{link_id:int}/edit')
    def edit(request: Request, link_id: int):
        return form_page(request, link_id)

    async def save(request, link_id=None):
        if response := guard(request): return response
        form = await request.form(max_fields=20)
        if not csrf(request, form): return HTMLResponse('CSRF 검증에 실패했습니다.', 400)
        try:
            with closing(connect_db()) as conn, conn:
                conn.execute('BEGIN IMMEDIATE')
                item = save_link(conn, form, link_id)
                audit(conn, request, 'SITE_LINK_UPDATE' if link_id is not None else 'SITE_LINK_CREATE',
                      '사이트 링크', item['id'], item['label'])
        except ValueError as exc:
            # Keep entered values; a stale form must explicitly reload before retrying.
            with closing(connect_db()) as conn:
                links = read_links(conn)
            context = dict(link={**dict(form), **{k: form.get(k) == '1' for k in FLAGS}},
                           editing=link_id is not None, version=form.get('version', ''),
                           maximum=len(links)+(0 if link_id is not None else 1), error=str(exc),
                           conflict=isinstance(exc, Conflict))
            return templates.TemplateResponse(request=request, name='admin/site_link_form.html', context=context,
                                               status_code=409 if isinstance(exc, Conflict) else 400)
        flash(request, SAVED)
        return RedirectResponse(PATH, 303)

    @app.post(PATH + '/new')
    async def create(request: Request):
        return await save(request)

    @app.post(PATH + '/{link_id:int}/edit')
    async def update(request: Request, link_id: int):
        return await save(request, link_id)

    async def quick(request, link_id=None):
        if response := guard(request): return response
        form = await request.form(max_fields=10)
        if not csrf(request, form): return JSONResponse({'error': 'CSRF 검증에 실패했습니다.'}, 400)
        try:
            with closing(connect_db()) as conn, conn:
                conn.execute('BEGIN IMMEDIATE')
                if link_id is None:
                    previous = {r['id']: r['sort_order'] for r in read_links(conn)}
                    reorder(conn, form)
                    for item in read_links(conn):
                        if previous[item['id']] != item['sort_order']:
                            audit(conn, request, 'SITE_LINK_REORDER', '사이트 링크', item['id'], item['label'])
                else:
                    item = toggle(conn, link_id, form)
                    audit(conn, request, 'SITE_LINK_TOGGLE', '사이트 링크', item['id'], item['label'])
                result = state(read_links(conn))
        except ValueError as exc:
            return JSONResponse({'error': str(exc)}, 409 if isinstance(exc, Conflict) else 400)
        return JSONResponse({**result, 'message': SAVED})

    @app.post(PATH + '/reorder')
    async def order(request: Request):
        return await quick(request)

    @app.post(PATH + '/{link_id:int}/toggle')
    async def switch(request: Request, link_id: int):
        return await quick(request, link_id)
