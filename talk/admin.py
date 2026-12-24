"""All TALK moderation uses the existing super-admin guard and durable audit log."""
import sqlite3
from contextlib import closing

from fastapi import Request
from admin_roles import require_admin, audit
from admin_ui import page_rows
from . import media
from .posts import FIELDS, POSTS
from .common import (TABS, need, text, number, day, link, category, save, redirect, today,
                     Invalid, PHASES)

SECTIONS = dict(TABS, comments="댓글", reports="신고", users="회원 활동", categories="카테고리", notices="공지사항")
FAQ_SELECT = """f.*,k.name,(SELECT '/uploads/'||file_path FROM talk_photos WHERE faq_id=f.id) photo"""


def editorial(c, section, row_id, form, store, created, uploads):
    table = "talk_" + ("faqs" if section == "faq" else section)
    if form.get("action") == "delete":
        need(section != "categories" and row_id)
        if section == "faq":
            c.execute("INSERT OR IGNORE INTO image_file_gc SELECT file_path FROM talk_photos WHERE faq_id=?", (row_id,))
            c.execute("DELETE FROM talk_photos WHERE faq_id=?", (row_id,))
        c.execute(f"DELETE FROM {table} WHERE id=?", (row_id,))
        return row_id
    part = form.get("section")
    if section == "categories":
        need(part in TABS)
        name = text(form, "name", 28, True)
        need(part == "faq" or "광고" not in name, "광고 분류는 추가할 수 없습니다.")
        need(not row_id or c.execute("SELECT 1 FROM talk_categories WHERE id=? AND section=?", (row_id, part)).fetchone())
        return save(c, table, dict(section=part, name=name, active=int("active" in form),
                                   position=number(form.get("position"), "position", 0, 9999)), row_id)
    flags = dict(published=int("published" in form), pinned=int("pinned" in form))
    if section == "faq":
        old = c.execute("SELECT category_id FROM talk_faqs WHERE id=?", (row_id,)).fetchone()
        values = dict(**flags, category_id=category(c, "faq", form, old[0] if old else 0),
                      position=number(form.get("position"), "position", 0, 9999), link=link(form, "link"),
                      question=text(form, "question", 160, True), answer=text(form, "answer", 5000, True))
        row_id = save(c, table, values, row_id)
        media.save_photos(c, store, created, form, uploads, "faq_id", row_id, 1)
        return row_id
    start, end = day(form, "start_date"), day(form, "end_date")
    need(part in ("all", "board", "network") and (not end or end >= start), "게시 기간과 범위를 확인해주세요.")
    return save(c, table, dict(**flags, section=part, start_date=start, end_date=end,
                title=text(form, "title", 100, True), body=text(form, "body", 3000, True)), row_id)


def listing(c, request, section):
    f = request.query_params
    q = text(f, "q", 100)
    clauses, args = [], []

    def where(test, *values):
        clauses.append(test)
        args.extend(values)

    order = "id DESC"
    if section == "faq":
        fields, source = FAQ_SELECT, "FROM talk_faqs f JOIN talk_categories k ON k.id=f.category_id"
        where("instr(lower(question||' '||answer),lower(?))", q)
        order = "pinned DESC,f.position,f.id"
    elif section == "categories":
        fields, source, order = "*", "FROM talk_categories", "section,position,id"
        where("instr(lower(name),lower(?))", q)
    elif section == "notices":
        fields, source = "*", "FROM talk_notices"
        where("instr(lower(title||' '||body),lower(?))", q)
    elif section in ("board","network","comments"):
        comment = section=="comments"
        if comment:
            fields = "x.*,p.section,p.title,u.nickname"
            source = "FROM talk_comments x JOIN talk_posts p ON p.id=x.post_id JOIN users u ON u.id=x.user_id"
            where("instr(lower(x.body||' '||u.nickname),lower(?))", q)
        else:
            fields, source = FIELDS, POSTS
            where("p.section=?", section)
            where("instr(lower(p.title||' '||p.body||' '||u.nickname),lower(?))", q)
            for key,column in (("category","p.category_id"),("region","p.region"),("phase","m.phase")):
                if f.get(key):
                    where(column+"=?", text(f,key,100))
        alias = "x" if comment else "p"
        order = alias+".id DESC"
        if f.get("date"):
            where(f"date({alias}.created_at,'+9 hours')=?",day(f,"date"))
        kind = "comment" if comment else section
        # Both identifiers come from the fixed admin section allowlist.
        flags = f"(SELECT count(*) FROM talk_reports WHERE target='{kind}' AND target_id={alias}.id)"
        if f.get("flagged"):
            where(flags + (">0" if f["flagged"]=="yes" else "=0"))
        fields += ", " + flags + " flags"
    elif section == "reports":
        fields = "r.*,u.nickname"
        source = "FROM talk_reports r JOIN users u ON u.id=r.target_user"
        where("instr(lower(r.reason||' '||r.detail||' '||u.nickname),lower(?))",q)
        if f.get("user"):
            where("target_user=?",number(f["user"]))
        if f.get("state"):
            where("state=?",text(f,"state",10))
        order="r.id DESC"
    elif section == "users":
        fields = """u.id,u.nickname,r.mode,r.until_day,
            (SELECT count(*) FROM talk_posts WHERE user_id=u.id AND section='board') posts,
            (SELECT count(*) FROM talk_posts WHERE user_id=u.id AND section='network') meetings,
            (SELECT count(*) FROM talk_comments WHERE user_id=u.id) comments,
            (SELECT count(*) FROM talk_reports WHERE target_user=u.id) reports"""
        source = "FROM users u LEFT JOIN talk_restrictions r ON r.user_id=u.id"
        where("instr(lower(u.nickname),lower(?))", q)
        order="u.id DESC"
    id_fields = {"board":"p.id", "network":"p.id", "comments":"x.id", "users":"u.id"}
    if f.get("id") and section in id_fields:
        where(id_fields[section]+"=?", number(f["id"]))
    return page_rows(c, request, fields, source, " AND ".join(clauses), args, order)


def moderate(c, section, target, action, form):
    if section=="reports":
        need(action in ("처리 완료","반려"))
        changed = c.execute("UPDATE talk_reports SET state=?,memo=?,updated_at=CURRENT_TIMESTAMP WHERE id=?",
                            (action,text(form,"memo",1000),target))
    elif section=="users":
        need(action in ("warn","write","ban","clear"))
        if action=="clear":
            c.execute("DELETE FROM talk_restrictions WHERE user_id=?", (target,))
            return
        until = day(form,"until_day")
        need(action!="write" or until, "글쓰기 제한 종료일을 입력해주세요.")
        need(not until or until>=today(), "오늘 이후의 종료일을 선택해주세요.")
        changed = c.execute("""INSERT INTO talk_restrictions(user_id,mode,until_day) VALUES(?,?,?)
            ON CONFLICT(user_id) DO UPDATE SET mode=excluded.mode,until_day=excluded.until_day,
            updated_at=CURRENT_TIMESTAMP""", (target,action,until))
    else:
        table = "talk_comments" if section=="comments" else "talk_posts"
        item = c.execute(f"SELECT * FROM {table} WHERE id=?", (target,)).fetchone()
        need(item and item["status"]!="deleted" and (section=="comments" or item["section"]==section), status=404)
        if action in ("hide","show","delete"):
            status = {"hide":"hidden","show":"visible","delete":"deleted"}[action]
            changed = c.execute(f"UPDATE {table} SET status=?,updated_at=CURRENT_TIMESTAMP WHERE id=?", (status,target))
            if section=="network" and action=="delete":
                c.execute("UPDATE talk_meetings SET manual='cancelled' WHERE post_id=?", (target,))
        elif action in ("pin","unpin") and section!="comments":
            changed = c.execute("UPDATE talk_posts SET pinned=? WHERE id=?", (int(action=="pin"),target))
        else:
            need(section=="network" and action in ("stopped","open","cancelled"))
            changed = c.execute("UPDATE talk_meetings SET manual=? WHERE post_id=? AND manual!='cancelled'", (action,target))
    need(changed.rowcount, "대상 상태를 확인해주세요.")


def register_admin(app, templates, db, csrf, flash, store):
    @app.get("/admin/talk")
    @app.get("/admin/talk/{section}")
    def console(request: Request, section: str = "faq"):
        if response := require_admin(request):
            return response
        need(section in SECTIONS, status=404)
        with closing(db()) as c:
            rows, pagination = listing(c, request, section)
            cats = c.execute("SELECT * FROM talk_categories ORDER BY position,id").fetchall()
            return templates.TemplateResponse(request=request, name="admin/talk.html",
                context=dict(section=section, sections=SECTIONS, rows=rows, pagination=pagination,
                             cats=cats, tabs=TABS, phases=PHASES, f=request.query_params))

    @app.post("/admin/talk/{section}")
    async def change(request: Request, section: str):
        if response := require_admin(request):
            return response
        need(section in SECTIONS)
        form = await request.form(max_files=1)
        need(csrf(request, form), "페이지를 새로고침해주세요.", status=403)
        row_id = number(form.get("id", 0), minimum=0)
        uploads = await media.prepare(form, 1) if section == "faq" else []
        action = text(form, "action", 20) or "save"
        try:
            with media.transaction(db, store) as (c, created):
                if section in ("faq", "categories", "notices"):
                    need(action in ("save","delete"))
                    row_id = editorial(c, section, row_id, form, store, created, uploads)
                else:
                    moderate(c, section, row_id, action, form)
                audit(c, request, "TALK " + action, SECTIONS[section], row_id)
        except sqlite3.IntegrityError:
            raise Invalid("이미 사용 중인 이름이거나 연결 정보를 확인해야 합니다.")
        flash(request, "변경 사항을 저장했습니다.")
        return redirect("/admin/talk/" + section)
