"""Shared FAQ ordering, search and escaped inline text for the reader and editor."""
import re
from markupsafe import Markup, escape

from .common import need, number, text

FIELDS = """f.*, k.name, (SELECT '/uploads/'||file_path FROM talk_photos WHERE faq_id=f.id) photo"""
SOURCE = "FROM talk_faqs f JOIN talk_categories k ON k.id=f.category_id"
ORDER = "f.pinned DESC, CASE WHEN f.pinned=1 THEN f.pin_position ELSE f.position END, f.position, f.id"
TITLE = "자주 묻는 질문 및 이용안내"
DESCRIPTION = ("제주노의 맛집·카페 검색, 장소 등록, 제주 이벤트, 회원 이용, 모임·동행, 광고 및 제휴에 관한 "
               "자주 묻는 질문과 답변을 확인해 보세요.")


def normalized(value):
    return " ".join(value.split()).casefold()


def filters(conn, params):
    conn.create_function("faq_text", 1, normalized, deterministic=True)
    q = " ".join(text(params, "q", 100).split())
    tests, values = [], []
    if q:
        tests.append("(instr(faq_text(f.question),?) OR instr(faq_text(f.answer),?))")
        values.extend([normalized(q)] * 2)
    if params.get("category"):
        tests.append("f.category_id=?")
        values.append(number(params["category"], "category"))
    return q, tests, values


def move(conn, row_id, direction):
    item = conn.execute("SELECT pinned FROM talk_faqs WHERE id=?", (row_id,)).fetchone()
    need(item, status=404)
    column = "pin_position" if item[0] else "position"
    rows = conn.execute(f"SELECT f.id,f.{column} FROM talk_faqs f WHERE pinned=? ORDER BY " + ORDER, (item[0],)).fetchall()
    ids, ranks = map(list, zip(*rows))
    i = ids.index(row_id)
    j = i + (1 if direction == "down" else -1)
    need(0 <= j < len(ids), "이 그룹에서는 더 이동할 수 없습니다.")
    # Preserve gaps and the other group's ranks. Break ties left by manually entered numbers.
    new = ranks[:] if ranks.count(ranks[i]) == ranks.count(ranks[j]) == 1 else list(range(1, len(ids)+1))
    new[i], new[j] = new[j], new[i]
    conn.executemany(f"UPDATE talk_faqs SET {column}=?,updated_at=CURRENT_TIMESTAMP WHERE id=?",
                     [(rank, key) for key, rank, old in zip(ids, new, ranks) if rank != old])


INSTAGRAM = "https://www.instagram.com/jeju_know/"
LINKS = {"FIND": "/find", "NEW": "/new", "EVENT": "/news", "MAP": "/map", "BEST": "/best",
         "TALK": "/talk", "내 활동": "/account", "문의하기": "/contact",
         "개인정보처리방침": "/privacy", "이용약관": "/terms", INSTAGRAM: INSTAGRAM}
TOKEN = re.compile(r"(?<![a-zA-Z0-9_])(?:FIND|NEW|EVENT|MAP|BEST|TALK)(?![a-zA-Z0-9_])|"
                   r"내 활동|문의하기|개인정보처리방침|이용약관|공식 오픈채팅|https?://[^\s]+")


def formatted(value, query="", channels=None):
    """Only fixed paths and an active, validated site link may become anchors."""
    # Compute spans before splitting the text, so e.g. "FIND : 지역" crosses the link.
    pattern = re.compile(r"\s+".join(map(re.escape, query.split())), re.I) if query else None
    matches = pattern.finditer(value) if pattern else iter(())
    current = next(matches, None)

    def highlighted(start, end, replacement=None):
        nonlocal current
        result = []
        matched = False
        while current and current.start() < end:
            left, right = max(start, current.start()), min(end, current.end())
            if left < right:
                matched = True
                result.extend([escape(value[start:left]), Markup("<mark>{}</mark>").format(value[left:right])])
                start = right
            if current.end() > end:
                break
            current = next(matches, None)
        if replacement:
            return Markup("<mark>{}</mark>").format(replacement) if matched else escape(replacement)
        return Markup("").join([*result, escape(value[start:end])])

    if channels is None:
        return highlighted(0, len(value))
    chat = next((item["url"] for item in channels if item["url"].startswith("https://open.kakao.com/o/")
                 and "오픈채팅" in item["label"]), "")
    parts, offset = [], 0
    for match in TOKEN.finditer(value):
        word = match[0]
        href = chat if word == "공식 오픈채팅" else LINKS.get(word)
        if not href:
            continue
        parts.append(highlighted(offset, match.start()))
        label = highlighted(match.start(), match.end(), "제주노 인스타그램 바로가기" if word == INSTAGRAM else None)
        anchor = (Markup('<a href="{}" target="_blank" rel="noopener noreferrer">{}</a>')
                  if href.startswith("https://") else Markup('<a href="{}">{}</a>'))
        parts.append(anchor.format(href, label))
        offset = match.end()
    return Markup("").join([*parts, highlighted(offset, len(value))])
