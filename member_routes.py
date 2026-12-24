"""Local member accounts and publishing using the existing news table and forms."""
import re
import secrets
import sqlite3
from contextlib import closing
from datetime import date, datetime, timezone

from fastapi import Request
from fastapi.responses import HTMLResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool

from admin_roles import audit
from auth_security import DUMMY_HASH, PASSWORD_HASHER, current_user, hash_password, rate_limited, safe_external_url, verify_password
from community_places import coordinates
from issue_review import candidates, submission_error, has_poster
from member_activity import register_activity_routes
from user_status import WAITING
from fastapi import HTTPException
from image_uploads import ImagePlan, ImageError, image_preview, FORM_BYTES
from issue_gallery import prepare as prepare_issue_images, gallery
from issue_times import time_error
from event_details import validate as validate_event, FIELDS as EVENT_FIELDS
from issue_discovery import allowed_categories


SIGNUP_PASSWORD_MIN_LENGTH = 8
SIGNUP_PASSWORD_MAX_LENGTH = 64



def validate_news(data, categories, *, require_dates=True):
    limits = {"title": 200, "summary": 600, "body": 20000, "venue": 200,
              "source_name": 100, "sponsor_name": 100, "slug": 120, "address": 300, "region": 100}
    if not data["title"] or data["category"] not in categories:
        return "제목과 카테고리를 확인해주세요."
    if any(len(data.get(key, "")) > limit for key, limit in limits.items()):
        return "입력 가능한 글자 수를 초과했습니다. 제목 200자, 요약 600자, 본문 20,000자 이내로 입력해주세요."
    if not all(safe_external_url(data.get(key, "")) for key in ("image_url", "external_url")):
        return "외부 링크와 이미지는 올바른 http 또는 https URL로 입력해주세요."
    try:
        for key in ("event_start", "event_end", "checked_at"):
            if data.get(key):
                if len(data[key]) != 10:
                    raise ValueError
                if date.fromisoformat(data[key]).isoformat() != data[key]:
                    raise ValueError
    except ValueError:
        return "날짜 형식을 확인해주세요."
    if data.get("event_start") and data.get("event_end") and data["event_start"] > data["event_end"]:
        return "종료일은 시작일 이후 날짜를 선택해주세요."
    if (require_dates or data.get("event_start") or data.get("event_end")) and not (data.get("event_start") and data.get("event_end")):
        return "시작일과 종료일을 모두 선택해주세요."
    if error := time_error(data):
        return error
    if error := validate_event(data):
        return error
    try:
        data["latitude"], data["longitude"] = coordinates(data.get("latitude"), data.get("longitude"))
    except ValueError as exc:
        return str(exc)
    return None


def register_member_routes(app, templates, connect_db, require_csrf, flash,
                           parse_news_form, row_to_news, admin_guard, categories, secret, image_store):
    def render(request, template, status=200, **context):
        context.update(signup_password_min_length=SIGNUP_PASSWORD_MIN_LENGTH,
                       signup_password_max_length=SIGNUP_PASSWORD_MAX_LENGTH)
        return templates.TemplateResponse(request=request, name=template, context=context, status_code=status)

    def redirect(url):
        return RedirectResponse(url, status_code=303)

    def login_destination(value):
        # Only known participation pages; never redirect to an arbitrary host.
        value = str(value or '')
        if re.fullmatch(r"/talk/(?:board|network)/(?:write(?:\?event=\d{1,18})?|\d{1,18}(?:/edit)?(?:#comments)?)|/account/talk", value):
            return value
        if value == "/account/reviews" or re.fullmatch(r"/place/[\w-]{1,512}#reviews", value):
            return value
        return value if len(value) <= 10000 and re.fullmatch(r'/issues/new|/map/register(?:\?[^\s#]*)?|/places/(?:new(?:\?from=new)?|[0-9]+/(?:edit|suggest))|/account/(?:places|issues|suggestions|inquiries|settings)|/account/inquiries/[0-9]+|/contact\?issue_id=[0-9]+', value) else '/account'

    def guard(request):
        if not current_user(request):
            return redirect("/login?next=/issues/new" if request.url.path == "/issues/new" else "/login")

    async def checked_form(request):
        form = await request.form()
        if not require_csrf(request, form):
            return None
        return form

    def csrf_error():
        return HTMLResponse("CSRF 검증에 실패했습니다. 페이지를 새로고침해주세요.", status_code=400)

    def limited(request, namespace, username="", limit=10, window=900):
        values = [("ip", request.client.host if request.client else "unknown")]
        if username:
            values.append(("account", username))
        return rate_limited(connect_db, secret, namespace, values, limit, window)

    def throttled():
        return HTMLResponse("요청이 너무 많습니다. 잠시 후 다시 시도해주세요.", status_code=429, headers={"Retry-After": "900"})

    def rotate(request, user_id):
        request.session.clear()
        request.session.update(user_id=user_id, csrf_token=secrets.token_urlsafe(32))
        request.scope["rotate_session"] = True

    @app.get("/signup", response_class=HTMLResponse)
    async def signup_get(request: Request):
        if current_user(request):
            return redirect("/account")
        return render(request, "member_auth.html", mode="signup", values={})

    @app.post("/signup")
    async def signup_post(request: Request):
        form = await checked_form(request)
        if form is None:
            return csrf_error()
        if limited(request, "signup", limit=5, window=3600):
            return throttled()
        username = str(form.get("username", "")).strip().lower()
        nickname = str(form.get("nickname", "")).strip()
        password = str(form.get("password", ""))
        password_confirm = str(form.get("password_confirm", ""))
        error = None
        if not re.fullmatch(r"[a-z0-9_]{3,30}", username):
            error = "아이디는 영문 소문자·숫자·밑줄로 3~30자 입력해주세요."
        elif not 2 <= len(nickname) <= 30 or any(ord(c) < 32 for c in nickname):
            error = "닉네임은 2~30자 입력해주세요."
        elif not all(SIGNUP_PASSWORD_MIN_LENGTH <= len(value) <= SIGNUP_PASSWORD_MAX_LENGTH
                     for value in (password, password_confirm)):
            error = f"비밀번호와 비밀번호 확인은 {SIGNUP_PASSWORD_MIN_LENGTH}~{SIGNUP_PASSWORD_MAX_LENGTH}자로 입력해주세요."
        elif password != password_confirm:
            error = "비밀번호 확인이 일치하지 않습니다."
        if not error:
            password_hash = await run_in_threadpool(hash_password, password)
            try:
                with closing(connect_db()) as conn, conn:
                    conn.execute("INSERT INTO users(username,password_hash,nickname) VALUES (?,?,?)", (username, password_hash, nickname))
            except sqlite3.IntegrityError:
                error = "이미 사용 중인 아이디입니다."
        if error:
            return render(request, "member_auth.html", status=400, mode="signup", error=error, values={"username": username, "nickname": nickname})
        flash(request, "가입이 완료되었습니다. 로그인해주세요.")
        return redirect("/login")

    @app.get("/login", response_class=HTMLResponse)
    async def login_get(request: Request):
        if current_user(request):
            return redirect(login_destination(request.query_params.get('next')))
        return render(request, "member_auth.html", mode="login", values={}, next_url=login_destination(request.query_params.get('next')))

    @app.post("/login")
    async def login_post(request: Request):
        form = await checked_form(request)
        if form is None:
            return csrf_error()
        username = str(form.get("username", "")).strip().lower()[:200]
        password = str(form.get("password", ""))
        if limited(request, "login", username):
            return throttled()
        with closing(connect_db()) as conn:
            user = conn.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        valid = await run_in_threadpool(verify_password, password, user["password_hash"] if user and user["password_hash"] else DUMMY_HASH)
        if not valid or not user or user["status"] != "active":
            return render(request, "member_auth.html", status=400, mode="login", values={"username": username}, next_url=login_destination(form.get('next')), error="아이디 또는 비밀번호를 확인해주세요.")
        with closing(connect_db()) as conn, conn:
            conn.execute("UPDATE users SET last_login_at=CURRENT_TIMESTAMP WHERE id=?", (user["id"],))
            if PASSWORD_HASHER.check_needs_rehash(user["password_hash"]):
                replacement = await run_in_threadpool(hash_password, password)
                conn.execute("UPDATE users SET password_hash=? WHERE id=?", (replacement, user["id"]))
        rotate(request, user["id"])
        return redirect(login_destination(form.get('next')))

    @app.post("/logout")
    async def logout(request: Request):
        if await checked_form(request) is None:
            return csrf_error()
        request.session.clear()
        request.scope["rotate_session"] = True
        return redirect("/")

    register_activity_routes(app, templates, connect_db)

    @app.post("/account/profile")
    async def update_profile(request: Request):
        if response := guard(request):
            return response
        form = await checked_form(request)
        if form is None:
            return csrf_error()
        nickname = str(form.get("nickname", "")).strip()
        if not 2 <= len(nickname) <= 30 or any(ord(c) < 32 for c in nickname):
            flash(request, "닉네임은 2~30자 입력해주세요.", "error")
        else:
            with closing(connect_db()) as conn, conn:
                conn.execute("UPDATE users SET nickname=?,updated_at=CURRENT_TIMESTAMP WHERE id=? AND status='active'", (nickname, current_user(request)["id"]))
            flash(request, "프로필을 저장했습니다.")
        return redirect("/account/settings#profile")

    @app.post("/account/password")
    async def change_password(request: Request):
        if response := guard(request):
            return response
        form = await checked_form(request)
        if form is None:
            return csrf_error()
        user_id = current_user(request)["id"]
        if limited(request, "password", str(user_id), limit=5):
            return throttled()
        with closing(connect_db()) as conn:
            user = conn.execute("SELECT password_hash FROM users WHERE id=?", (user_id,)).fetchone()
        password = str(form.get("password", ""))
        if not await run_in_threadpool(verify_password, str(form.get("current_password", "")), user[0]):
            flash(request, "현재 비밀번호를 확인해주세요.", "error")
        elif not 12 <= len(password) <= 128 or password != form.get("password_confirm"):
            flash(request, "새 비밀번호를 12~128자로 입력하고 확인을 일치시켜주세요.", "error")
        else:
            replacement = await run_in_threadpool(hash_password, password)
            with closing(connect_db()) as conn, conn:
                conn.execute("UPDATE users SET password_hash=?,updated_at=CURRENT_TIMESTAMP WHERE id=?", (replacement, user_id))
                conn.execute("DELETE FROM auth_sessions WHERE user_id=?", (user_id,))
            rotate(request, user_id)
            flash(request, "비밀번호를 변경했습니다. 다른 기기의 로그인은 해제되었습니다.")
        return redirect("/account/settings#password")

    @app.post("/account/delete")
    async def delete_account(request: Request):
        if response := guard(request):
            return response
        form = await checked_form(request)
        if form is None:
            return csrf_error()
        user_id = current_user(request)["id"]
        if limited(request, "withdraw", str(user_id), limit=5):
            return throttled()
        with closing(connect_db()) as conn:
            user = conn.execute("SELECT password_hash FROM users WHERE id=?", (user_id,)).fetchone()
        if form.get("confirm_delete") != "yes" or not await run_in_threadpool(verify_password, str(form.get("current_password", "")), user[0]):
            flash(request, "탈퇴 안내에 동의하고 현재 비밀번호를 확인해주세요.", "error")
            return redirect("/account/settings#withdraw")
        with closing(connect_db()) as conn, conn:
            conn.execute("UPDATE users SET username=?,nickname='탈퇴한 사용자',password_hash='',status='deleted',last_login_at=NULL,updated_at=CURRENT_TIMESTAMP WHERE id=?", ("deleted-" + secrets.token_hex(16), user_id))
            from talk.account import withdraw_account
            withdraw_account(conn, user_id)
            conn.execute("DELETE FROM auth_sessions WHERE user_id=?", (user_id,))
        request.session.clear()
        request.scope["rotate_session"] = True
        flash(request, "탈퇴가 완료되었습니다. 작성한 글은 ‘탈퇴한 사용자’로 남습니다.")
        return redirect("/login")

    def owned_post(request, news_id):
        with closing(connect_db()) as conn:
            post = conn.execute("SELECT * FROM news_posts WHERE id=? AND deleted_at IS NULL", (news_id,)).fetchone()
        if not post:
            return None, HTMLResponse("게시물을 찾을 수 없습니다.", status_code=404)
        if post["author_type"] != "user" or post["author_id"] != current_user(request)["id"]:
            return None, HTMLResponse("본인의 게시물만 관리할 수 있습니다.", status_code=403)
        if post["approval_status"] != "pending":
            return None, HTMLResponse(f"{WAITING.label} 중인 EVENT만 수정하거나 취소할 수 있습니다.", status_code=403)
        return post, None

    @app.get("/issues/new", response_class=HTMLResponse)
    async def user_issue_new_get(request: Request):
        if response := guard(request):
            return response
        return render(request, "member_issue_form.html", item=None, kakao_map_key=app.state.kakao_map_key)

    @app.post("/issues/image-preview")
    async def user_issue_image_preview(request: Request):
        if response := guard(request):
            return response
        form = await request.form(max_files=1, max_fields=5, max_part_size=FORM_BYTES)
        if not require_csrf(request, form):
            return csrf_error()
        if limited(request, "issue_image_preview", str(current_user(request)["id"]), limit=90, window=900):
            return throttled()
        return await image_preview(form)

    @app.get("/issues/{news_id}/edit", response_class=HTMLResponse)
    async def user_issue_edit_get(request: Request, news_id: int):
        if response := guard(request):
            return response
        post, response = owned_post(request, news_id)
        if response:
            return response
        return render(request, "member_issue_form.html", item=row_to_news(post), kakao_map_key=app.state.kakao_map_key)

    async def save_issue(request, news_id=None):
        if response := guard(request):
            return response
        post = None
        if news_id:
            post, response = owned_post(request, news_id)
            if response:
                return response
        form, data = await parse_news_form(request, post)
        if not require_csrf(request, form):
            return csrf_error()
        if limited(request, "publish", str(current_user(request)["id"]), limit=30, window=3600):
            return throttled()
        error = request.state.issue_time_error or validate_news(data, allowed_categories(post))
        with closing(connect_db()) as conn:
            error = error or submission_error(conn, data, post)
            similar = [] if error else candidates(conn, {**data, "id": news_id}, public_only=True)
        def problem(message, status=400):
            return render(request, "member_issue_form.html", status=status, item={**data, "id": news_id,
                "images": image_store.list("issues", news_id) if news_id else [],
                "additional_images": gallery(image_store, news_id) if news_id else []},
                error=message, duplicates=similar, kakao_map_key=app.state.kakao_map_key)
        if error:
            return problem(error)
        if similar and form.get("duplicate_ack") != "1":
            return problem("비슷한 EVENT가 이미 등록되어 있습니다.", 409)
        try:
            plan = await prepare_issue_images(image_store, form)
        except ImageError as exc:
            return problem(str(exc))
        # Publication, authorship, review and map flags never come from the member.
        fields = ("title", "category", "summary", "body", "venue", "event_start", "event_end", "start_time",
                  "end_time", "time_mode", "region", "address", "latitude", "longitude", "external_url", "source_name", "show_on_map", *EVENT_FIELDS)
        if not data["address"]:
            data["latitude"] = data["longitude"] = None
        data["show_on_map"] = int(data["latitude"] is not None and data["longitude"] is not None)
        values = [data[key] for key in fields]
        user_id = current_user(request)["id"]
        try:
            with plan.transaction() as conn:
                if not has_poster(conn, plan, news_id):
                    raise ImageError("대표이미지 1장을 등록해주세요.")
                if post:
                    updated = conn.execute("UPDATE news_posts SET " + ",".join(key + "=?" for key in fields) +
                        ",review_version=review_version+1,updated_at=CURRENT_TIMESTAMP WHERE id=? AND author_id=? "
                        "AND author_type='user' AND approval_status='pending' AND deleted_at IS NULL", (*values, news_id, user_id))
                    if not updated.rowcount:
                        raise HTTPException(409, "검토 상태가 변경되었습니다. 내 활동에서 확인해주세요.")
                else:
                    recent = conn.execute("SELECT count(*) FROM news_posts WHERE author_type='user' AND author_id=? "
                        "AND datetime(created_at)>=datetime('now','-1 minute')", (user_id,)).fetchone()[0]
                    if recent >= 2:
                        raise HTTPException(429, "1분에 2건까지 등록할 수 있습니다. 잠시 후 다시 시도해주세요.", headers={"Retry-After":"60"})
                    slug = "issue-" + secrets.token_hex(12)
                    news_id = conn.execute("INSERT INTO news_posts (" + ",".join(fields) +
                        ",slug,author_id,author_type,approval_status,published) VALUES (" + ",".join("?" for _ in fields) +
                        ",?,?,'user','pending',0)", (*values, slug, user_id)).lastrowid
                plan.apply(conn, news_id)
        except ImageError as exc:
            return problem(str(exc))
        if post:
            flash(request, f"{WAITING.label} 중인 EVENT를 수정했습니다.")
            return redirect("/account/issues")
        return redirect("/issues/submitted")

    @app.get("/issues/submitted", response_class=HTMLResponse)
    async def submission_done(request: Request):
        if response := guard(request):
            return response
        return render(request, "issue_submitted.html")

    @app.post("/issues/new")
    async def user_issue_new_post(request: Request):
        return await save_issue(request)

    @app.post("/issues/{news_id}/edit")
    async def user_issue_edit_post(request: Request, news_id: int):
        return await save_issue(request, news_id)

    @app.post("/issues/{news_id}/delete")
    async def user_issue_delete(request: Request, news_id: int):
        if response := guard(request):
            return response
        if await checked_form(request) is None:
            return csrf_error()
        post, response = owned_post(request, news_id)
        if response:
            return response
        plan = ImagePlan(image_store, "issues")
        with plan.transaction() as conn:
            updated = conn.execute("UPDATE news_posts SET deleted_at=CURRENT_TIMESTAMP,published=0,updated_at=CURRENT_TIMESTAMP "
                "WHERE id=? AND author_id=? AND author_type='user' AND deleted_at IS NULL AND approval_status='pending'", (news_id, current_user(request)["id"]))
            if not updated.rowcount:
                raise HTTPException(409, "이미 검토되었거나 취소된 EVENT입니다.")
            plan.delete_owner(conn, news_id)
        flash(request, "게시물을 삭제했습니다.")
        return redirect("/account/issues")

    @app.get("/admin/users", response_class=HTMLResponse)
    async def admin_users(request: Request):
        return app.state.admin_ui.users(request)

    @app.post("/admin/users/{user_id}/status")
    async def admin_user_status(request: Request, user_id: int):
        if response := admin_guard(request):
            return response
        form = await checked_form(request)
        if form is None:
            return csrf_error()
        status = form.get("status")
        if status not in ("active", "blocked"):
            return HTMLResponse("잘못된 상태입니다.", status_code=400)
        if current_user(request) and current_user(request)["id"] == user_id:
            return HTMLResponse("현재 로그인한 관리자의 상태는 변경할 수 없습니다.", status_code=400)
        with closing(connect_db()) as conn, conn:
            changed = conn.execute("UPDATE users SET status=?,updated_at=CURRENT_TIMESTAMP WHERE id=? AND status<>'deleted'", (status, user_id))
            if not changed.rowcount:
                return HTMLResponse("회원을 찾을 수 없습니다.",status_code=404)
            audit(conn,request,"회원 이용 제한" if status=="blocked" else "회원 이용 제한 해제","회원",user_id)
            if status == "blocked":
                conn.execute("DELETE FROM auth_sessions WHERE user_id=?", (user_id,))
        flash(request, "사용자 상태를 변경했습니다. 차단 시 모든 로그인이 해제됩니다.")
        return redirect("/admin/users")

    @app.get("/admin/user-posts", response_class=HTMLResponse)
    async def admin_user_posts(request: Request):
        return app.state.admin_ui.issues(request, user_only=True)
