"""Public reads and member actions. Only use internal, allowlisted column identifiers."""
import secrets
from collections import defaultdict

from admin_settings import catalog
from .common import (allowed, blocked, category, insert, need, number, owner, save, text, REASONS)

NOT_FOUND = "삭제되었거나 볼 수 없는 게시글입니다."
PUBLIC_PLACE = "p.published=1 AND COALESCE(p.is_example,0)=0 AND p.deleted_at IS NULL AND p.merged_into_id IS NULL"
COUNTS = """(SELECT count(*) FROM talk_likes WHERE post_id=p.id) likes,
    EXISTS(SELECT 1 FROM talk_likes WHERE post_id=p.id AND user_id=:me) liked,
    (SELECT count(*) FROM talk_comments x WHERE x.post_id=p.id AND x.status='visible' AND NOT EXISTS
       (SELECT 1 FROM talk_blocks WHERE (user_id=:me AND blocked=x.user_id)
         OR (user_id=x.user_id AND blocked=:me))) replies"""
POSTS = """ FROM talk_posts p JOIN users u ON u.id=p.user_id JOIN talk_categories k ON k.id=p.category_id
            LEFT JOIN talk_availability m ON m.post_id=p.id """
FIELDS = """p.*,u.nickname,k.name category,datetime(p.created_at,'+9 hours') posted,m.*,
           (SELECT '/uploads/'||file_path FROM talk_photos i WHERE i.post_id=p.id AND position=0) cover"""
VISIBLE = """p.status='visible' AND NOT EXISTS(SELECT 1 FROM talk_blocks WHERE
             (user_id=:me AND blocked=p.user_id) OR (user_id=p.user_id AND blocked=:me))"""


def feed(c, section, f, user):
    page = number(f.get("page", 1), "page", 1, 1000000)
    args = dict(me=user, section=section, offset=(page-1)*15)
    clauses = [VISIBLE, "p.section=:section"]
    for key, field in (("category", "p.category_id"), ("region", "p.region")):
        if f.get(key):
            clauses.append(field + "=:" + key)
            args[key] = text(f, key, 100)
    if f.get("q"):
        clauses.append("instr(lower(p.title||' '||p.body),lower(:q))")
        args["q"] = text(f, "q", 100)
    # One point per like or visible comment (including replies). Newest breaks ties.
    order = {"popular": "(likes+replies) DESC,", "comments": "replies DESC,"}.get(f.get("sort"), "")
    if section == "network":
        for key, field in (("kind", "m.kind"), ("cost", "m.cost"), ("event", "m.event_id")):
            if f.get(key):
                clauses.append(field + "=:" + key)
                args[key] = text(f, key, 40)
        if f.get("date"):
            args["day"] = text(f, "date", 10)
            clauses.append("m.start_date<>'' AND m.start_date<=:day AND (m.end_date='' OR m.end_date>=:day)")
        phase = f.get("phase", "모집 중만 보기")
        if phase == "모집 중만 보기":
            clauses.append("m.phase IN ('모집 중','마감 임박')")
        elif phase != "모든 모임":
            clauses.append("m.phase=:phase")
            args["phase"] = phase
    sql = f"""SELECT * FROM (SELECT {FIELDS},{COUNTS} {POSTS} WHERE {' AND '.join(clauses)})
              ORDER BY pinned DESC,{order} id DESC LIMIT 16 OFFSET :offset"""
    rows = c.execute(sql, args).fetchall()
    return rows[:15], page+1 if len(rows)>15 else None


def get_post(c, post_id, user, section=None, *, exiting=False):
    args = dict(me=user, id=number(post_id))
    row = c.execute(f"SELECT {FIELDS},{COUNTS} {POSTS} WHERE p.id=:id" +
                    ("" if exiting else " AND " + VISIBLE), args).fetchone()
    need(row and (not section or row["section"] == section), NOT_FOUND, status=404)
    return dict(row)


def attachments(c, key, ids, decorate):
    result = defaultdict(list)
    if not ids:
        return result
    marks = ",".join("?" for _ in ids)
    rows = c.execute(f"""SELECT a.{key} ref,p.*,k.slug category_slug,k.name category_name
        FROM talk_attachments a JOIN places p ON p.id=a.place_id LEFT JOIN categories k ON k.id=p.category_id
        WHERE {PUBLIC_PLACE} AND a.{key} IN ({marks}) ORDER BY a.position""", ids)
    for row in rows:
        place = decorate(row, public=True)
        result[row["ref"]].append({k: place.get(k) for k in
            ("id","slug","name","region_label","category","category_name","image_url","is_pick","status_label")})
    return result


def attach(c, form, key, row_id):
    places = [number(i, "places") for i in form.getlist("places")]
    need(len(places) <= 3 and len(set(places)) == len(places), "서로 다른 장소를 최대 3곳 선택해주세요.", "places")
    c.execute(f"DELETE FROM talk_attachments WHERE {key}=? AND place_id IS NOT NULL", (row_id,))
    for i, place in enumerate(places):
        need(c.execute(f"SELECT 1 FROM places p WHERE {PUBLIC_PLACE} AND id=?", (place,)).fetchone(),
             "공개된 장소만 첨부할 수 있습니다.", "places")
        c.execute(f"INSERT INTO talk_attachments({key},place_id,position) VALUES(?,?,?)", (row_id, place, i))


def nonce(form):
    return text(form, "nonce", 64) or secrets.token_hex(16)


def save_post(c, section, user, edit, form):
    allowed(c, user)
    old = {}
    if edit:
        old = get_post(c, edit, user, section)
        owner(old, user)
    token = nonce(form)
    if not edit:
        prior = c.execute("SELECT id FROM talk_posts WHERE user_id=? AND nonce=?", (user, token)).fetchone()
        if prior:
            return prior[0], True
    region = text(form, "region", 100)
    need(not region or region == old.get("region") or region in [i["value"] for i in catalog(c, "region")],
         "지역을 확인해주세요.", "region")
    values = dict(section=section, user_id=user, category_id=category(c, section, form, old.get("category_id")),
                  region=region, title=text(form, "title", 60, True), body=text(form, "body", 3000, True))
    if not edit:
        values["nonce"] = token
    post_id = save(c, "talk_posts", values, edit)
    attach(c, form, "post_id", post_id)
    c.execute("DELETE FROM talk_drafts WHERE user_id=? AND section=? AND post_key=?", (user, section, edit))
    return post_id, False


def comments(c, post_id, user, decorate):
    rows = c.execute("""SELECT x.id,x.parent_id,x.body,x.user_id,x.status,u.nickname,
        datetime(x.created_at,'+9 hours') posted,(SELECT count(*) FROM talk_likes WHERE comment_id=x.id) likes,
        EXISTS(SELECT 1 FROM talk_likes WHERE comment_id=x.id AND user_id=:me) liked,
        EXISTS(SELECT 1 FROM talk_blocks WHERE (user_id=:me AND blocked=x.user_id)
          OR (user_id=x.user_id AND blocked=:me)) blocked
        FROM talk_comments x JOIN users u ON x.user_id=u.id WHERE x.post_id=:id
        ORDER BY coalesce(x.parent_id,x.id),x.id""", dict(me=user, id=post_id)).fetchall()
    visible = {r["id"] for r in rows if not r["blocked"] and r["status"]=="visible"}
    parents = {r["parent_id"] for r in rows if r["id"] in visible}
    links = attachments(c, "comment_id", tuple(visible), decorate)
    result = []
    for row in rows:
        if row["id"] in visible:
            result.append(dict(row, places=links[row["id"]]))
        elif row["id"] in parents:
            result.append(dict(id=row["id"], removed=True, deleted=row["status"]=="deleted" and not row["blocked"]))
    return result


def interact(c, post, user, form, action):
    pid = post["id"]
    target = post
    cid = number(form.get("comment", 0), "comment", 0)
    if cid:
        target = c.execute("SELECT * FROM talk_comments WHERE id=? AND post_id=? AND status='visible'",
                           (cid, pid)).fetchone()
        need(target, "댓글을 찾을 수 없습니다.", status=404)
    if action in ("delete", "revise"):
        owner(target, user)
        table, key = ("talk_comments", "comment_id") if cid else ("talk_posts", "post_id")
        if action == "delete":
            c.execute(f"UPDATE {table} SET status='deleted',updated_at=CURRENT_TIMESTAMP WHERE id=?", (target["id"],))
            if not cid and post["section"] == "network":
                c.execute("UPDATE talk_meetings SET manual='cancelled' WHERE post_id=?", (pid,))
            return "삭제했습니다."
        need(cid)
        save(c, table, dict(body=text(form, "body", 1000, True)), cid)
        attach(c, form, key, cid)
        return "댓글을 수정했습니다."
    other = target["user_id"]
    if action == "report":
        reason = form.get("reason")
        need(user != other and reason in REASONS, "신고 사유를 선택해주세요.", "reason")
        kind = "user" if form.get("person") else "comment" if cid else post["section"]
        detail = text(form, "detail", 1000, reason=="기타")
        result = c.execute("""INSERT INTO talk_reports(reporter,target_user,target,target_id,reason,detail)
            VALUES(?,?,?,?,?,?) ON CONFLICT(reporter,target,target_id) DO NOTHING""",
            (user, other, kind, other if kind=="user" else target["id"], reason, detail))
        need(result.rowcount, "이미 신고한 대상입니다.", status=409)
        return "신고가 접수되었습니다. 확인 후 필요한 조치를 진행하겠습니다."
    if action == "block":
        need(other != user)
        c.execute("INSERT OR IGNORE INTO talk_blocks(user_id,blocked) VALUES(?,?)", (user, other))
        return "차단했습니다. 기존 모임 참여는 유지됩니다. 나의 TALK에서 탈퇴하거나 차단 해제 후 신고할 수 있어요."
    need(not blocked(c, user, other), "차단한 회원과 상호작용할 수 없습니다.", status=403)
    if action == "like":
        key, item = ("comment_id", cid) if cid else ("post_id", pid)
        if form.get("liked") == "1":
            c.execute(f"INSERT OR IGNORE INTO talk_likes({key},user_id) VALUES(?,?)", (item, user))
        else:
            c.execute(f"DELETE FROM talk_likes WHERE {key}=? AND user_id=?", (item, user))
        return ""
    need(action == "comment" and (not cid or not target["parent_id"]), "답글에는 다시 답글을 달 수 없습니다.")
    token = nonce(form)
    found = c.execute("SELECT 1 FROM talk_comments WHERE user_id=? AND nonce=?", (user,token)).fetchone()
    if not found:
        new_id = insert(c, "talk_comments", dict(body=text(form, "body", 1000, True), post_id=pid,
                        user_id=user, parent_id=cid or None, nonce=token))
        attach(c, form, "comment_id", new_id)
    return "댓글을 등록했습니다."
