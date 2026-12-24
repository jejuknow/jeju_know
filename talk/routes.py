"""Server-rendered TALK. Private values never enter the public post query."""
from contextlib import closing
import json
import secrets
from urllib.parse import urlencode, urlsplit, parse_qsl

from fastapi import Request
from fastapi.responses import JSONResponse

from admin_roles import identity, SUPER
from public_seo import absolute_image, summary, page_metadata
from image_uploads import image_preview
from . import posts, media, meetings
from .common import (Invalid, need, TABS, categories, text, number, uid, restriction, today,
                     KINDS, COSTS, REASONS, PHASES, allowed, owner, check_request, login, redirect)
from .admin import register_admin
from .account import register_account


def page_url(request, **changes):
    params = dict(request.query_params)
    params.pop("page", None)
    params.update(changes)
    query = urlencode({key: value for key, value in params.items() if value})
    return request.url.path + ("?" + query if query else "")


def list_link(request, section):
    """Retain the discovery URL even when the user taps before JS is loaded."""
    base = "/talk/" + section
    try:
        ref = urlsplit(request.headers.get("referer", ""))
        if (ref.scheme, ref.netloc, ref.path) == (request.url.scheme, request.url.netloc, base):
            keys = {"q","region","category","kind","phase","date","sort","cost","event","page"}
            args = [(key,value) for key,value in parse_qsl(ref.query,keep_blank_values=True) if key in keys]
            if args:
                return base + "?" + urlencode(args)
    except ValueError:
        pass
    return base


def notices(c, section):
    return c.execute("""SELECT title,body,pinned FROM talk_notices WHERE published=1
        AND section IN ('all',?) AND start_date<=? AND (end_date='' OR end_date>=?)
        ORDER BY pinned DESC,id DESC LIMIT 10""", (section, today(), today())).fetchall()


def register(app, templates, db, csrf, flash, secret, store, decorate, place_categories):
    def render(request, view, section, *, status=200, title="", description="", cover="", **context):
        seo = page_metadata(request, description or "제주 이야기를 나누고, 함께해요.")
        seo.update(title=(title or TABS.get(section, "나의 TALK")) + " | 제주노 JEJU_KNOW",
                   description=summary(description or seo["description"]), image=absolute_image(cover))
        params = request.query_params
        rule = None
        if uid(request):
            with closing(db()) as c:
                rule = restriction(c, uid(request))
        return templates.TemplateResponse(request=request, name="talk/" + view + ".html",
            status_code=status, headers={"Cache-Control": "private, no-store"},
            context=dict(section=section, tabs=TABS, seo=seo, f=params, rule=rule,
                         operator=(identity(request) or {}).get("role") == SUPER,
                         url=lambda **kw: page_url(request, **kw), **context))

    @app.exception_handler(Invalid)
    async def invalid(request: Request, exc: Invalid):
        if request.headers.get("x-requested-with") == "fetch":
            return JSONResponse({"detail": exc.message, "field": exc.field}, status_code=exc.status)
        section = "network" if "/network" in request.url.path else "board"
        return render(request, "error", section, status=exc.status, message=exc.message)

    @app.get("/talk/faq")
    @app.get("/talk/faq/{question_id:int}")
    def faq(request: Request, question_id: int = 0):
        params = request.query_params
        q = text(params, "q", 100)
        cat = params.get("category", "")
        with closing(db()) as c:
            rows = c.execute("""SELECT f.*,k.name,(SELECT '/uploads/'||file_path FROM talk_photos
                              WHERE faq_id=f.id) AS photo FROM talk_faqs f JOIN talk_categories k ON k.id=f.category_id
                              WHERE f.published=1 AND (?='' OR f.category_id=?)
                              AND (?=0 OR f.id=?) AND instr(lower(question||' '||answer),lower(?))
                              ORDER BY pinned DESC,f.position,f.id""",
                             (cat, cat, number(question_id, minimum=0), question_id, q)).fetchall()
            need(not question_id or rows, "공개된 질문을 찾을 수 없습니다.", status=404)
            return render(request, "faq", "faq", title=rows[0]["question"] if question_id else "",
                          description=rows[0]["answer"] if question_id else "",
                          cover=rows[0]["photo"] if question_id else "",
                          questions=rows, selected=question_id, cats=categories(c, "faq"),
                          notices=notices(c, "faq"))

    register_admin(app, templates, db, csrf, flash, store)

    def check(request, form, bucket="action"):
        return check_request(db, secret, csrf, request, form, bucket)

    register_account(app, db, render, check, flash)

    @app.post("/talk/image-preview")
    async def preview(request: Request):
        form = await request.form(max_files=1)
        user = check(request, form, "image")
        with closing(db()) as c:
            allowed(c, user)
        return await image_preview(form)

    @app.get("/talk")
    def talk(request: Request):
        return redirect(page_url(request).replace("/talk", "/talk/board", 1))

    @app.get("/talk/{section}")
    def listing(request: Request, section: str):
        need(section in ("board","network"), status=404)
        network = section == "network"
        with closing(db()) as c:
            rows, more = posts.feed(c, section, request.query_params, uid(request))
            event = None
            write = "/talk/" + section + "/write"
            if network and request.query_params.get("event"):
                event = meetings.event(c,request.query_params["event"])
                need(event, "현재 공개된 EVENT를 찾지 못했습니다.", status=404)
                write += "?event=" + str(event["id"])
            return render(request, "list", section, rows=rows, cats=categories(c, section),
                          more=page_url(request, page=more) if more else "", notices=notices(c, section),
                          phases=PHASES, kinds=KINDS, costs=COSTS, event=event, write_url=write,
                          write_text="모임 만들기" if network else "글쓰기",
                          title="제주 " + TABS[section])

    @app.get("/talk/{section}/write")
    @app.get("/talk/{section}/{edit:int}/edit")
    def compose(request: Request, section: str, edit: int = 0):
        need(section in ("board","network"), status=404)
        user = uid(request)
        if not user:
            return login(page_url(request))
        with closing(db()) as c:
            allowed(c, user)
            data, event = {}, None
            if edit:
                data = posts.get_post(c, edit, user, section)
                owner(data, user)
            if section=="network":
                if edit:
                    data.update(meetings.private(c,edit,user))
                    event = meetings.event(c,data["event_id"])
                elif request.query_params.get("event"):
                    event = meetings.event(c,request.query_params["event"])
                    need(event, "공개된 EVENT를 찾을 수 없습니다.", status=404)
                    data.update(meetings.defaults(event))
            pics = media.photos(c, "post_id", edit)
            links = posts.attachments(c, "post_id", [edit], decorate)[edit]
            draft = c.execute("SELECT content FROM talk_drafts WHERE user_id=? AND section=? AND post_key=?",
                              (user, section, edit)).fetchone()
            return render(request, "write", section, title="수정하기" if edit else "글쓰기", narrow=True,
                          edits=edit, data=data, pics=pics, places=links, available=place_categories(),
                          cats=categories(c, section, data.get("category_id")), token=secrets.token_hex(16),
                          kinds=KINDS, costs=COSTS, event=event, draft=json.loads(draft[0]) if draft else None)

    @app.post("/talk/{section}/write")
    @app.post("/talk/{section}/{edit:int}/edit")
    async def publish(request: Request, section: str, edit: int = 0):
        need(section in ("board","network"), status=404)
        maximum = 5 if section=="board" else 6
        form = await request.form(max_files=maximum)
        draft = form.get("action") == "draft"
        user = check(request, form, "action" if draft else "publish")
        with closing(db()) as c, c:
            if draft:
                need(section=="board")
                c.execute("BEGIN IMMEDIATE")
            allowed(c, user)
            if edit:
                owner(posts.get_post(c, edit, user, section), user)
            if draft:
                values = {key: text(form, key, size) for key,size in
                          (("title",60),("body",3000),("category_id",18),("region",100))}
                c.execute("""INSERT INTO talk_drafts(user_id,section,post_key,content) VALUES(?,?,?,?)
                         ON CONFLICT(user_id,section,post_key) DO UPDATE SET content=excluded.content,
                         updated_at=CURRENT_TIMESTAMP""", (user,section,edit,json.dumps(values)))
                return JSONResponse({"saved":True})
        uploads = await media.prepare(form, maximum)
        with media.transaction(db, store) as (c, created):
            pid, duplicate = posts.save_post(c, section, user, edit, form)
            if not duplicate:
                if section=="network":
                    meetings.save_meeting(c,pid,form,edit)
                media.save_photos(c, store, created, form, uploads, "post_id", pid, maximum)
        target = f"/talk/{section}/{pid}"
        if request.headers.get("x-requested-with") == "fetch":
            return JSONResponse({"redirect":target})
        return redirect(target)

    @app.get("/talk/{section}/{post_id:int}")
    def detail(request: Request, section: str, post_id: int):
        user = uid(request)
        with closing(db()) as c:
            c.execute("BEGIN")
            post = posts.get_post(c, post_id, user, section)
            pics = media.photos(c, "post_id", post_id)
            places = posts.attachments(c, "post_id", [post_id], decorate)[post_id]
            extra = meetings.context(c,post,user) if section=="network" else {}
            return render(request, "detail", section, narrow=True, back=list_link(request,section),
                          title=post["title"], description=post["body"],
                          cover=post["cover"], post=post, places=places, token=secrets.token_hex(16),
                          gallery=dict(name=post["title"], image_url=post["cover"], images=pics[1:], merged_images=[]),
                          available=place_categories() if user else [], comments=posts.comments(c, post_id,user,decorate),
                          mine=user==post["user_id"], reasons=REASONS, **extra)

    @app.post("/talk/{section}/{post_id:int}/{action}")
    async def interact(request: Request, section: str, post_id: int, action: str):
        form = await request.form()
        user = check(request, form, action if action in ("comment","report") else "action")
        with closing(db()) as c, c:
            c.execute("BEGIN IMMEDIATE")
            allowed(c, user, "exit" if action in ("delete","withdraw","block") else
                    "action" if action in ("like","report") else "write")
            post = posts.get_post(c, post_id, user, section, exiting=action in ("withdraw","delete"))
            if section=="network" and action in meetings.ACTIONS:
                message = meetings.act(c, post, user, form, action)
            else:
                message = posts.interact(c, post, user, form, action)
            if action=="like" and request.headers.get("x-requested-with")=="fetch":
                cid = int(form.get("comment",0))
                key, target = ("comment_id",cid) if cid else ("post_id",post_id)
                count = c.execute(f"SELECT count(*) FROM talk_likes WHERE {key}=?", (target,)).fetchone()[0]
                return JSONResponse({"liked":form.get("liked")=="1","count":count})
        if message:
            flash(request, message)
        path = f"/talk/{section}"
        if action=="block" or (action=="delete" and not form.get("comment")):
            return redirect(path)
        anchor = "#comments" if action in ("comment","revise","delete") or form.get("comment") else ""
        return redirect(f"{path}/{post_id}{anchor}")
