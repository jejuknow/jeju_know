"""Opaque, revocable server sessions and password/validation primitives."""
import base64
import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import time
import threading
from contextlib import closing
from urllib.parse import urlsplit

from argon2 import PasswordHasher, Type
from argon2.exceptions import VerificationError, InvalidHashError
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import MutableHeaders
from starlette.requests import HTTPConnection
from starlette.responses import Response
from starlette.formparsers import MultiPartException
from image_limits import MAX_FILE_BYTES, FORM_BYTES, BODY_LIMIT_MESSAGE, MEMBER_PLACE_SLOTS, ADMIN_PLACE_SLOTS

# OWASP Argon2id baseline: 19 MiB, two passes, one lane, random salt per hash.
PASSWORD_HASHER = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1, type=Type.ID)
DUMMY_HASH = PASSWORD_HASHER.hash(secrets.token_urlsafe(32))
COOKIE_NAME = "jejuno_session"
MEMBER_SESSION_SECONDS = 7 * 86400
ADMIN_SESSION_SECONDS = 8 * 3600
HASH_SLOTS = threading.BoundedSemaphore(2)


def hash_password(password):
    with HASH_SLOTS:
        return PASSWORD_HASHER.hash(password)


def verify_password(password, stored):
    if len(password) > 128:
        return False
    try:
        if stored.startswith("$argon2id$"):
            with HASH_SLOTS:
                return PASSWORD_HASHER.verify(stored, password)
        # Existing administrators keep their credentials; rehash on successful login.
        algorithm, iterations, salt, digest = stored.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), base64.b64decode(salt), int(iterations))
        return hmac.compare_digest(actual, base64.b64decode(digest))
    except (VerificationError, InvalidHashError, ValueError, TypeError):
        return False


def safe_external_url(value):
    if not value:
        return True
    if len(value) > 2048 or re.search(r'[\s<>"\'\\\x00-\x1f]', value):
        return False
    try:
        url = urlsplit(value)
        url.port  # Reject malformed ports as well as malformed hosts.
        return url.scheme in ("https", "http") and bool(url.hostname) and url.username is None and url.password is None
    except ValueError:
        return False


def current_user(request):
    return request.scope.get("member")


class ServerSessionMiddleware:
    """Cookie contains only a random token; SQLite stores its SHA-256 digest.

    Updating an existing session never inserts it again after concurrent revocation.
    Rotation is explicit at authentication boundaries. Expiry is absolute, not sliding.
    """
    def __init__(self, app, database, secure=True):
        self.app, self.database, self.secure = app, database, secure

    def connect(self):
        conn = sqlite3.connect(self.database, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def load(self, token_hash, now):
        with closing(self.connect()) as conn, conn:
            row = conn.execute("SELECT * FROM auth_sessions WHERE token_hash=? AND expires_at>?", (token_hash, now)).fetchone()
            if not row:
                return {}, None, None, None
            member = None
            if row["user_id"]:
                member = conn.execute("SELECT id,username,nickname,role,status,created_at FROM users WHERE id=? AND status='active'", (row["user_id"],)).fetchone()
                if not member:
                    conn.execute("DELETE FROM auth_sessions WHERE token_hash=?", (token_hash,))
                    return {}, None, None, None
            data = json.loads(row["data"])
            admin = None
            if row["admin_id"]:
                admin = conn.execute("""SELECT id,username,display_name,role,auth_version FROM admins
                    WHERE id=? AND is_active=1 AND auth_version=?""",
                    (row["admin_id"], data.get("admin_version", 1))).fetchone()
                if not admin:
                    conn.execute("DELETE FROM auth_sessions WHERE token_hash=?", (token_hash,))
                    return {}, None, None, None
                admin = dict(admin)
            elif member and member["role"] == "admin":
                # Compatibility for pre-existing operator members, never a dedicated super administrator.
                admin = dict(member_id=member["id"], username=member["username"],
                             display_name=member["nickname"], role="sub_admin")
            if admin:
                # Existing sessions were issued for seven days. Derive their original
                # issue time once; never extend them when applying the shorter limit.
                issued = data.get("auth_issued_at", row["expires_at"] - MEMBER_SESSION_SECONDS)
                if now >= issued + ADMIN_SESSION_SECONDS:
                    conn.execute("DELETE FROM auth_sessions WHERE token_hash=?", (token_hash,))
                    return {}, None, None, None
            return data, dict(member) if member else None, row["expires_at"], admin

    def save(self, old_hash, data, expiry, rotate):
        now = int(time.time())
        with closing(self.connect()) as conn, conn:
            conn.execute("DELETE FROM auth_sessions WHERE expires_at<=?", (now,))
            if rotate or not data:
                conn.execute("DELETE FROM auth_sessions WHERE token_hash=?", (old_hash,))
            if not data:
                return "", 0
            user_id, admin_id = data.get("user_id"), data.get("admin_id")
            member = conn.execute("SELECT role FROM users WHERE id=? AND status='active'", (user_id,)).fetchone() if user_id else None
            if user_id and not member:
                return "", 0
            if admin_id and not conn.execute(
                "SELECT 1 FROM admins WHERE id=? AND is_active=1 AND auth_version=?",
                (admin_id, data.get("admin_version", 1))
            ).fetchone():
                return "", 0
            if rotate or not expiry:
                token = secrets.token_urlsafe(32)
                is_admin = admin_id or (member and member["role"] == "admin")
                age = ADMIN_SESSION_SECONDS if is_admin else MEMBER_SESSION_SECONDS if user_id else 3600
                if is_admin:
                    data["auth_issued_at"] = now
                conn.execute("INSERT INTO auth_sessions VALUES (?,?,?,?,?)", (hashlib.sha256(token.encode()).hexdigest(), json.dumps(data), user_id, admin_id, now + age))
                return token, age
            conn.execute("UPDATE auth_sessions SET data=?,user_id=?,admin_id=? WHERE token_hash=? AND expires_at>?", (json.dumps(data), user_id, admin_id, old_hash, now))
            return None, 0

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        connection = HTTPConnection(scope)
        token = connection.cookies.get(COOKIE_NAME, "")
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        data, member, expiry, admin = await run_in_threadpool(self.load, token_hash, int(time.time()))
        scope["session"], scope["member"], scope["admin_identity"] = data, member, admin
        original = json.dumps(data, sort_keys=True)
        # Stream multipart files to Starlette's spooled files, never buffer a whole request.
        if scope["method"] in ("POST", "PUT", "PATCH", "DELETE"):
            limit = FORM_BYTES
            if connection.headers.get("content-type", "").lower().startswith("multipart/form-data"):
                if (data.get("admin_id") or (member and member["role"] == "admin")) and re.fullmatch(r"/admin/places/(?:new|\d+/edit)", scope["path"]):
                    limit += ADMIN_PLACE_SLOTS * MAX_FILE_BYTES
                elif member and re.fullmatch(r"/map/register|/places/(?:new|\d+/edit)", scope["path"]):
                    limit += MEMBER_PLACE_SLOTS * MAX_FILE_BYTES
                elif member and scope["path"] == "/api/place-photos/prepare":
                    limit += MAX_FILE_BYTES
                elif member and re.fullmatch(r"/talk/(board|network)/(write|\d+/edit)", scope["path"]):
                    limit += (5 if "/board/" in scope["path"] else 6) * MAX_FILE_BYTES
                elif (admin and scope["path"] == "/admin/talk/faq") or (member and scope["path"] == "/talk/image-preview"):
                    limit += MAX_FILE_BYTES
                elif (((data.get("admin_id") or (member and member["role"] == "admin")) and re.fullmatch(r"/admin/news/(?:new|\d+/edit)", scope["path"]))
                      or (member and re.fullmatch(r"/issues/(?:new|\d+/edit)", scope["path"]))):
                    limit += 6 * MAX_FILE_BYTES
                elif (((data.get("admin_id") or (member and member["role"] == "admin")) and re.fullmatch(r"/admin/(?:news|ads|best)/(?:new|\d+/edit|image-preview)", scope["path"]))
                      or (member and scope["path"] == "/issues/image-preview")):
                    limit += MAX_FILE_BYTES
            length = connection.headers.get("content-length", "")
            if length.isdigit() and int(length) > limit:
                return await Response(BODY_LIMIT_MESSAGE, status_code=413)(scope, receive, send)
            received = 0
            original_receive = receive
            async def bounded_receive():
                nonlocal received
                message = await original_receive()
                received += len(message.get("body", b""))
                if received > limit:
                    # MultipartParser closes all partially spooled files on this exception.
                    raise MultiPartException(BODY_LIMIT_MESSAGE)
                return message
            receive = bounded_receive

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-Content-Type-Options"] = "nosniff"
                headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
                headers["Content-Security-Policy"] = "object-src 'none'; base-uri 'self'; frame-ancestors 'self'"
                # Start source restrictions in report-only mode: existing inline code,
                # Kakao map tiles and user-provided external pictures must keep working.
                headers["Content-Security-Policy-Report-Only"] = (
                    "default-src 'self'; script-src 'self' 'unsafe-inline' https://dapi.kakao.com https://*.daumcdn.net https://*.kakao.com; "
                    "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: https: http:; "
                    "font-src 'self' data:; connect-src 'self' https://*.kakao.com https://*.daum.net https://*.daumcdn.net; "
                    "frame-src 'self' https://*.daum.net https://*.kakao.com; worker-src 'self' blob:; form-action 'self'"
                )
                headers["Permissions-Policy"] = "geolocation=(self), camera=(), microphone=()"
                if self.secure and scope.get('scheme') == 'https' and connection.url.hostname in ('www.jeju-know.com', 'jeju-know.com'):
                    headers["Strict-Transport-Security"] = "max-age=31536000"
                if "text/html" in headers.get("content-type", "") or scope["path"].startswith(("/account", "/admin")):
                    headers["Cache-Control"] = "no-store"
                rotate = scope.get("rotate_session", False)
                if rotate or json.dumps(scope["session"], sort_keys=True) != original:
                    new_token, age = await run_in_threadpool(self.save, token_hash, scope["session"], expiry, rotate)
                    if new_token is not None:
                        cookie = Response()
                        cookie.set_cookie(COOKIE_NAME, new_token, max_age=age, secure=self.secure, httponly=True, samesite="lax", path="/")
                        headers.append("set-cookie", cookie.headers["set-cookie"])
            await send(message)
        await self.app(scope, receive, send_wrapper)


def rate_limited(connect_db, secret, namespace, values, limit=10, window=900):
    """Atomic SQLite counters survive deploys. HMAC keys avoid retaining raw IP/usernames."""
    now = int(time.time())
    keys = [hmac.new(secret.encode(), f"{namespace}:{kind}:{value}".encode(), hashlib.sha256).hexdigest() for kind, value in values]
    with closing(connect_db()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("DELETE FROM auth_rate_limits WHERE expires_at<=?", (now,))
        for key in keys:
            row = conn.execute("SELECT attempts FROM auth_rate_limits WHERE key_hash=?", (key,)).fetchone()
            if row and row[0] >= limit:
                return True
        for key in keys:
            conn.execute("INSERT INTO auth_rate_limits VALUES (?,1,?) ON CONFLICT(key_hash) DO UPDATE SET attempts=attempts+1", (key, now + window))
    return False
