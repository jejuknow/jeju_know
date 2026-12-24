"""Small, shared validation and permission boundaries for TALK."""
import os
import re
from datetime import date, datetime
from urllib.parse import quote, urlsplit

from fastapi.responses import RedirectResponse

from auth_security import current_user, rate_limited, safe_external_url
from community_migrations import KST

TABS = {"faq": "이용안내", "board": "정보공유", "network": "모임·동행"}
REASONS = ("광고 및 홍보", "도배 및 스팸", "욕설 및 비방", "허위 정보", "불법적인 내용",
           "개인정보 노출", "부적절한 만남 유도", "사기 및 금전 요구", "기타")
KINDS = ("일회성 모임", "정기 모임", "상시 모집")
COSTS = ("무료", "각자 부담", "참가비 있음")
PHASES = ("모집 중", "마감 임박", "모집 완료", "모임 종료", "모집 취소")
STATES = {"pending": "승인 대기", "approved": "승인 완료", "rejected": "거절",
          "revoked": "승인 취소", "withdrawn": "신청 취소"}
# All thresholds are per member, per rolling counter window (seconds).
LIMITS = {"publish": (6, 300), "comment": (20, 60), "report": (10, 300),
          "image": (30, 300), "action": (90, 60)}


class Invalid(Exception):
    def __init__(self, message, field="", status=400):
        self.message, self.field, self.status = message, field, status


def need(ok, message="입력 내용을 확인해주세요.", field="", status=400):
    if not ok:
        raise Invalid(message, field, status)


def today():
    return datetime.now(KST).date().isoformat()


def text(form, key, size, required=False):
    value = form.get(key, "")
    need(isinstance(value, str), field=key)
    value = value.strip().replace("\r\n", "\n")
    need(not required or value, "필수 항목을 입력해주세요.", key)
    need(len(value) <= size and "\x00" not in value, f"{size}자 이내로 입력해주세요.", key)
    return value


def number(value, key="id", minimum=1, maximum=10**18-1):
    need(re.fullmatch(r"[0-9]{1,18}", str(value)) and minimum <= int(value) <= maximum,
         "숫자 또는 선택 항목을 확인해주세요.", key)
    return int(value)


def day(form, key):
    value = text(form, key, 10)
    if value:
        try:
            need(date.fromisoformat(value).isoformat() == value, field=key)
        except ValueError:
            raise Invalid("올바른 날짜를 입력해주세요.", key)
    return value


def link(form, key, chat=False):
    value = text(form, key, 2048)
    if value:
        if not chat and re.fullmatch(r"/(?!/)[^\s\\\x00-\x1f]*", value):
            return value
        need(safe_external_url(value), "올바른 링크를 입력해주세요.", key)
        url = urlsplit(value)
        if chat:
            need(url.scheme == "https" and url.netloc.lower() == "open.kakao.com"
                 and re.fullmatch(r"/o/[A-Za-z0-9_-]+/?", url.path),
                 "카카오 오픈채팅 HTTPS 링크를 입력해주세요.", key)
    return value


def categories(c, section, current=0):
    return c.execute("""SELECT * FROM talk_categories WHERE section=? AND (active=1 OR id=?)
                        ORDER BY position,id""", (section, current)).fetchall()


def category(c, section, form, old=0):
    key = number(form.get("category_id"), "category_id")
    need(any(r["id"] == key for r in categories(c, section, old)), "카테고리를 선택해주세요.", "category_id")
    return key


def uid(request):
    return (current_user(request) or {}).get("id", 0)


def login(path):
    return RedirectResponse("/login?next=" + quote(path, safe="/"), 303)


def redirect(path):
    return RedirectResponse(path, 303)


def check_request(db, secret, csrf, request, form, bucket="action"):
    user = uid(request)
    need(user, "로그인하고 이야기에 참여해 보세요.", status=401)
    need(csrf(request, form), "페이지를 새로고침해주세요.", status=403)
    limit, window = LIMITS[bucket]
    setting = os.getenv("TALK_" + bucket.upper() + "_LIMIT", "")
    if setting.isdecimal() and len(setting) <= 5:
        limit = max(1, int(setting))
    need(not rate_limited(db, secret, "talk-" + bucket, [("member", user)], limit, window),
         "잠시 후 다시 시도해주세요.", status=429)
    return user


def restriction(c, user):
    return c.execute("""SELECT mode,until_day FROM talk_restrictions WHERE user_id=?
                        AND (until_day='' OR until_day>=?)""", (user, today())).fetchone()


def allowed(c, user, action="write"):
    need(c.execute("SELECT 1 FROM users WHERE id=? AND status='active'", (user,)).fetchone(),
         "로그인 상태를 확인해주세요.", status=403)
    rule = restriction(c, user)
    if rule and action != "exit":
        need(rule["mode"] != "ban" and not (rule["mode"] == "write" and action == "write"),
             "TALK 이용이 제한되어 있습니다.", status=403)


def blocked(c, user, other):
    return c.execute("""SELECT 1 FROM talk_blocks WHERE (user_id=? AND blocked=?)
                       OR (blocked=? AND user_id=?)""", (user, other, user, other)).fetchone()


def owner(row, user):
    need(row and row["user_id"] == user, "본인만 관리할 수 있습니다.", status=403)


def insert(c, table, values):
    # Keys always come from hard-coded field lists, never raw form keys.
    columns = ",".join(values)
    params = ",".join("?" for _ in values)
    return c.execute(f"INSERT INTO {table}({columns}) VALUES({params})", tuple(values.values())).lastrowid


def update(c, table, values, key, row_id):
    fields = ",".join(f"{column}=?" for column in values)
    c.execute(f"UPDATE {table} SET {fields} WHERE {key}=?", [*values.values(), row_id])


def save(c, table, values, row_id):
    if not row_id:
        return insert(c, table, values)
    need(c.execute(f"SELECT 1 FROM {table} WHERE id=?", (row_id,)).fetchone(), status=404)
    update(c, table, values, "id", row_id)
    if table != "talk_categories":
        c.execute(f"UPDATE {table} SET updated_at=CURRENT_TIMESTAMP WHERE id=?", (row_id,))
    return row_id
