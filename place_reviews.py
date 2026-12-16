"""Visitor experiences are independent of the editorial PICK and verification flags."""
from contextlib import closing
from urllib.parse import quote

from fastapi import Request
from fastapi.responses import HTMLResponse, RedirectResponse

from admin_roles import audit
from admin_ui import admin_return, integer, page_rows
from auth_security import current_user, rate_limited
from sqlite_migrations import verified_migration

VERSION = "20261216_place_reviews"
PAGE_SIZE = 10
MENU_EXAMPLES = {"food": "고기국수", "cafe": "말차라떼"}
PUBLIC_PLACE = ("p.published=1 AND COALESCE(p.is_example,0)=0 "
                "AND p.deleted_at IS NULL AND p.merged_into_id IS NULL")
SUMMARY = "COUNT(*) AS review_count, ROUND(AVG(rating),1) AS review_average"
AUTHOR = "CASE WHEN u.status='deleted' THEN '탈퇴한 사용자' ELSE u.nickname END AS nickname"


def migrate(database):
    with verified_migration(database, VERSION, "jejuno-before-place-reviews") as conn:
        if conn is None:
            return
        conn.execute("""CREATE TABLE place_reviews (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            place_id INTEGER NOT NULL REFERENCES places(id) ON DELETE RESTRICT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            rating INTEGER NOT NULL CHECK(typeof(rating)='integer' AND rating BETWEEN 1 AND 5),
            content TEXT NOT NULL CHECK(length(trim(content)) BETWEEN 2 AND 1000),
            recommended_menu TEXT NOT NULL DEFAULT '' CHECK(length(recommended_menu)<=100),
            status TEXT NOT NULL DEFAULT 'visible' CHECK(status IN ('visible','hidden')),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(place_id,user_id))""")
        conn.execute("""CREATE INDEX reviews_by_place ON place_reviews
                        (place_id,status,created_at DESC,id DESC)""")
        conn.execute("CREATE INDEX reviews_by_user ON place_reviews(user_id,updated_at DESC)")


def add_map_summaries(conn, places):
    # One grouped read even when MAP returns the entire island.
    rows = conn.execute(f"""SELECT place_id,{SUMMARY} FROM place_reviews
                            WHERE status='visible' GROUP BY place_id""")
    stats = {row["place_id"]: (row["review_count"], row["review_average"]) for row in rows}
    for place in places:
        place["review_count"], place["review_average"] = stats.get(place["id"], (0, None))


def detail_context(conn, request, place):
    uid = (current_user(request) or {}).get("id")
    pid = place["id"]
    summary = conn.execute(f"""SELECT {SUMMARY} FROM place_reviews
                               WHERE place_id=? AND status='visible'""", (pid,)).fetchone()
    mine = conn.execute("""SELECT id,rating,content,recommended_menu,status,
                           date(created_at,'+9 hours') AS day
                           FROM place_reviews WHERE place_id=? AND user_id=?""", (pid, uid)).fetchone() if uid else None
    # The author's card stays above the paginated list. Keep it in the public
    # aggregate when visible, but exclude it before applying LIMIT/OFFSET.
    other_count = summary["review_count"] - int(mine is not None and mine["status"] == "visible")
    pages = max(1, (other_count + PAGE_SIZE - 1) // PAGE_SIZE)
    page = integer(request.query_params.get("reviews_page"), 1, 1, pages)
    rows = conn.execute(f"""SELECT r.id,r.content,r.rating,r.recommended_menu,{AUTHOR},
                            date(r.created_at,'+9 hours') AS day
                            FROM place_reviews r JOIN users u ON u.id=r.user_id
                            WHERE r.place_id=? AND r.status='visible' AND r.id IS NOT ?
                            ORDER BY r.created_at DESC,r.id DESC LIMIT ? OFFSET ?""",
                        (pid, mine["id"] if mine else None, PAGE_SIZE, (page - 1) * PAGE_SIZE)).fetchall()
    category = place["category_slug"]
    return dict(summary, reviews=rows, my_review=mine, reviews_page=page, reviews_pages=pages,
                review_subject={"food": "이 식당은", "cafe": "이 카페는"}.get(category, "이곳은"),
                menu_example=MENU_EXAMPLES.get(category),
                review_login="/login?next=" + quote("/place/" + place["slug"] + "#reviews", safe=""))


def validate(form, category):
    rating = str(form.get("rating", ""))
    content = str(form.get("content", "")).strip()
    menu = str(form.get("recommended_menu", "")).strip() if category in MENU_EXAMPLES else ""
    if rating not in ("1", "2", "3", "4", "5"):
        raise ValueError("별점을 선택해주세요.")
    if not 2 <= len(content) <= 1000 or "\x00" in content:
        raise ValueError("리뷰 내용을 2자 이상 1,000자 이하로 입력해주세요.")
    if len(menu) > 100 or "\x00" in menu:
        raise ValueError("추천 메뉴는 100자 이내로 입력해주세요.")
    return int(rating), content, menu


def register(app, templates, db, csrf, flash, guard, secret, render_detail):
    async def change(request, action, *, place_id=None, review_id=None):
        user = current_user(request)
        if not user:
            return HTMLResponse("로그인이 필요합니다.", 401)
        form = await request.form(max_files=0, max_fields=8)
        if not csrf(request, form):
            return HTMLResponse("페이지를 새로고침한 뒤 다시 시도해주세요.", 400)
        uid = user["id"]
        if rate_limited(db, secret, "place-review", [("member", str(uid))], limit=20, window=300):
            return HTMLResponse("잠시 후 다시 시도해주세요.", 429)
        if not 0 < (review_id if review_id is not None else place_id) < 2**63:
            return HTMLResponse("장소 또는 리뷰를 찾을 수 없습니다.", 404)
        error = None
        feedback = "review"
        with closing(db()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            if not conn.execute("SELECT 1 FROM users WHERE id=? AND status='active'", (uid,)).fetchone():
                return HTMLResponse("로그인이 필요합니다.", 401)
            if review_id is not None:
                review = conn.execute("SELECT place_id,user_id FROM place_reviews WHERE id=?", (review_id,)).fetchone()
                if not review:
                    return HTMLResponse("리뷰를 찾을 수 없습니다.", 404)
                if review["user_id"] != uid:
                    return HTMLResponse("본인의 리뷰만 변경할 수 있습니다.", 403)
                place_id = review["place_id"]
            place = conn.execute(f"""SELECT p.slug,c.slug AS category_slug FROM places p
                LEFT JOIN categories c ON c.id=p.category_id WHERE p.id=? AND {PUBLIC_PLACE}""",
                                 (place_id,)).fetchone()
            if not place:
                return HTMLResponse("공개된 장소를 찾을 수 없습니다.", 404)
            if action == "delete":
                conn.execute("DELETE FROM place_reviews WHERE id=? AND user_id=?", (review_id, uid))
                message = "리뷰가 삭제됐어요."
            else:
                try:
                    values = validate(form, place["category_slug"])
                except ValueError as exc:
                    error = str(exc)
                else:
                    if action == "create":
                        inserted = conn.execute("""INSERT INTO place_reviews
                            (place_id,user_id,rating,content,recommended_menu) VALUES (?,?,?,?,?)
                            ON CONFLICT(place_id,user_id) DO NOTHING""", (place_id, uid, *values))
                        message = "리뷰가 등록됐어요."
                        if not inserted.rowcount:
                            message, feedback = "이미 작성한 리뷰가 있습니다.", "review-notice"
                    else:
                        # Author edits never undo an administrator's moderation.
                        conn.execute("""UPDATE place_reviews SET rating=?,content=?,recommended_menu=?,
                            updated_at=strftime('%Y-%m-%d %H:%M:%f','now') WHERE id=? AND user_id=?""",
                                     (*values, review_id, uid))
                        message = "리뷰가 수정됐어요."
        if error:
            return render_detail(request, place["slug"], error, form)
        flash(request, message, feedback)
        return RedirectResponse("/place/" + quote(place["slug"], safe="") + "#reviews", 303)

    @app.post("/places/{place_id}/reviews")
    async def create(request: Request, place_id: int):
        return await change(request, "create", place_id=place_id)

    @app.post("/reviews/{review_id}/edit")
    async def update(request: Request, review_id: int):
        return await change(request, "edit", review_id=review_id)

    @app.post("/reviews/{review_id}/delete")
    async def delete(request: Request, review_id: int):
        return await change(request, "delete", review_id=review_id)

    @app.get("/admin/reviews")
    def moderation(request: Request):
        if response := guard(request):
            return response
        status = request.query_params.get("status", "")
        filtered = status in ("visible", "hidden")
        with closing(db()) as conn:
            rows, page = page_rows(conn, request,
                f"r.id,r.rating,r.content,r.recommended_menu,r.status,p.name,{AUTHOR},date(r.created_at,'+9 hours') AS day",
                "FROM place_reviews r JOIN places p ON p.id=r.place_id JOIN users u ON u.id=r.user_id",
                "r.status=?" if filtered else "1", [status] if filtered else [], "r.created_at DESC,r.id DESC")
        return templates.TemplateResponse(request=request, name="admin/reviews.html",
            context=dict(reviews=rows, pagination=page, selected_status=status if filtered else ""))

    @app.post("/admin/reviews/{review_id}/{action}")
    async def moderate(request: Request, review_id: int, action: str):
        if response := guard(request):
            return response
        form = await request.form()
        if not csrf(request, form):
            return HTMLResponse("페이지를 새로고침한 뒤 다시 시도해주세요.", 400)
        actions = {"hide": "리뷰 숨김", "show": "리뷰 다시 공개", "delete": "리뷰 삭제"}
        if action not in actions or not 0 < review_id < 2**63:
            return HTMLResponse("잘못된 요청입니다.", 400)
        with closing(db()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("""SELECT p.name FROM place_reviews r JOIN places p ON p.id=r.place_id
                                  WHERE r.id=?""", (review_id,)).fetchone()
            if not row:
                return HTMLResponse("리뷰를 찾을 수 없습니다.", 404)
            if action == "delete":
                conn.execute("DELETE FROM place_reviews WHERE id=?", (review_id,))
            else:
                conn.execute("UPDATE place_reviews SET status=? WHERE id=?",
                             ("hidden" if action == "hide" else "visible", review_id))
            audit(conn, request, actions[action], "장소 리뷰", review_id, row["name"])
        flash(request, actions[action] + " 처리를 완료했습니다.")
        return RedirectResponse(admin_return(form, "/admin/reviews"), 303)
