"""Preview with python -m talk.faq_seed DATABASE. Write once with --apply."""
import argparse
import json
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path
from unicodedata import normalize

from sqlite_migrations import verified_migration
from .schema import CATEGORIES, reserve_faq_id

VERSION = "20261224_faq_content_v1"


def content():
    rows = json.loads(Path(__file__).with_name("faq_content.json").read_text(encoding="utf-8"))
    expected = Counter(dict(zip(CATEGORIES["faq"], (8, 6, 5, 5, 3, 3))))
    if (Counter(r["category"] for r in rows) != expected or
            [r["seed_key"] for r in rows] != [f"jejuknow-faq-{i:03d}" for i in range(1, 31)] or
            [r["position"] for r in rows] != list(range(1, 31)) or
            sorted(r["pin_position"] for r in rows if r["pin_position"]) != [1, 2, 3, 4, 5] or
            any(not 0 < len(r["question"]) <= 160 or not 0 < len(r["answer"]) <= 5000 for r in rows)):
        raise ValueError("FAQ 원본의 분류, 식별값, 내용과 순서를 확인해주세요.")
    return rows


def question_key(question):
    return " ".join(normalize("NFKC", question).casefold().split())


def plan(conn):
    categories = dict(conn.execute("SELECT name,id FROM talk_categories WHERE section='faq' AND active=1"))
    questions = {question_key(q): i for i, q in conn.execute("SELECT id,question FROM talk_faqs")}
    registered = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='talk_faq_registry'").fetchone()
    done = set()
    if registered:
        done = {r[0] for r in conn.execute("SELECT seed_key FROM talk_faq_registry WHERE seed_key IS NOT NULL")}
    result = []
    for row in content():
        duplicate = questions.get(question_key(row["question"]))
        category = categories.get(row["category"])
        if row["seed_key"] in done:
            state = "이력 제외"
        elif duplicate is not None:
            state = "동일 질문 제외"
        elif not category:
            state = "분류 확인"
        else:
            state = "비공개 검토" if row["review_note"] else "공개"
        result.append(dict(row, state=state, category_id=category, duplicate_of=duplicate))
    return result


def run(database, *, apply=False):
    path = Path(database).resolve(strict=True)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as conn:
        conn.execute("BEGIN")
        preview = plan(conn)
        if not apply or all(r["state"] == "이력 제외" for r in preview):
            return preview
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='talk_faq_registry'").fetchone():
            raise ValueError("FAQ 스키마 마이그레이션 후 실행해주세요.")
    with verified_migration(path, VERSION, "jejuno-before-faq-content") as conn:
        if conn is None:
            # A concurrent import completed first. Never report unapplied rows as new.
            result = run(path, apply=False)
            if any(r["state"] != "이력 제외" for r in result):
                raise ValueError("등록 이력이 일치하지 않습니다. 기존 데이터를 확인해주세요.")
            return result
        # Resolve current categories and duplicates again after taking the write lock.
        rows = plan(conn)
        if any(r["state"] == "분류 확인" for r in rows):
            raise ValueError("기존 FAQ 카테고리 이름과 활성 상태를 확인해주세요. 등록을 취소했습니다.")
        for r in rows:
            if r["state"] == "이력 제외":
                continue
            key = reserve_faq_id(conn, r["seed_key"], r["duplicate_of"], r["review_note"])
            if r["duplicate_of"] is not None:
                continue
            conn.execute("""INSERT INTO talk_faqs
                (id,category_id,question,answer,position,pinned,pin_position,published)
                VALUES(?,?,?,?,?,?,?,?)""", (key, r["category_id"], r["question"], r["answer"],
                r["position"], int(bool(r["pin_position"])), r["pin_position"], int(r["state"] == "공개")))
        return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("--apply", action="store_true", help="백업 후 일괄 등록")
    args = parser.parse_args()
    results = run(args.database, apply=args.apply)
    totals = Counter(r["state"] for r in results)
    print("등록 결과" if args.apply else "미리보기 (쓰기 없음)", "신규", totals["공개"] + totals["비공개 검토"], dict(totals))
    for item in results:
        print(item["seed_key"], item["state"], item["category"], item["question"],
              item["review_note"] if item["state"] == "비공개 검토" else "")
