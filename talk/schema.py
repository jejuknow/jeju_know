"""Additive community schema. Run every statement inside the verified backup transaction."""
from sqlite_migrations import verified_migration

VERSION = "20261224_talk_v1"
CATEGORIES = {
    "faq": ("서비스 이용", "장소 등록", "이벤트", "회원", "광고·제휴", "기타"),
    "board": ("맛집·카페", "여행·관광", "제주생활", "실시간", "질문·추천", "자유"),
    "network": ("여행·동행", "맛집·카페", "운동·레저", "문화·취미", "친목·교류", "비즈니스", "크리에이터", "기타"),
}

DDL = """
CREATE TABLE talk_categories (
 id INTEGER PRIMARY KEY, section TEXT NOT NULL CHECK(section IN ('board','network','faq')),
 name TEXT NOT NULL, position INTEGER NOT NULL, active INTEGER NOT NULL DEFAULT 1,
 UNIQUE(section,name), UNIQUE(id,section)
);
CREATE TABLE talk_faqs (
 id INTEGER PRIMARY KEY, category_id INTEGER NOT NULL REFERENCES talk_categories,
 question TEXT NOT NULL, answer TEXT NOT NULL, link TEXT NOT NULL DEFAULT '',
 pinned INTEGER NOT NULL, position INTEGER NOT NULL, published INTEGER NOT NULL,
 created_at TEXT DEFAULT CURRENT_TIMESTAMP, updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE talk_posts (
 id INTEGER PRIMARY KEY, section TEXT NOT NULL CHECK(section IN ('board','network')),
 user_id INTEGER NOT NULL REFERENCES users, category_id INTEGER NOT NULL,
 region TEXT NOT NULL, title TEXT NOT NULL CHECK(length(title) BETWEEN 1 AND 60),
 body TEXT NOT NULL CHECK(length(body) BETWEEN 1 AND 3000),
 status TEXT NOT NULL DEFAULT 'visible' CHECK(status IN ('visible','hidden','deleted')),
 pinned INTEGER NOT NULL DEFAULT 0, nonce TEXT NOT NULL,
 created_at TEXT DEFAULT CURRENT_TIMESTAMP, updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
 FOREIGN KEY(category_id,section) REFERENCES talk_categories(id,section), UNIQUE(user_id,nonce)
);
CREATE INDEX talk_feed ON talk_posts(section,status,id DESC);
CREATE INDEX talk_filters ON talk_posts(category_id,region,status,id DESC);
CREATE TABLE talk_meetings (
 post_id INTEGER PRIMARY KEY REFERENCES talk_posts, event_id INTEGER REFERENCES news_posts ON DELETE SET NULL,
 kind TEXT NOT NULL CHECK(kind IN ('일회성 모임','정기 모임','상시 모집')),
 venue TEXT NOT NULL, cycle TEXT NOT NULL, undecided INTEGER NOT NULL,
 start_date TEXT NOT NULL, end_date TEXT NOT NULL, start_time TEXT NOT NULL, end_time TEXT NOT NULL,
 deadline TEXT NOT NULL, capacity INTEGER NOT NULL CHECK(capacity>=2),
 cost TEXT NOT NULL CHECK(cost IN ('무료','각자 부담','참가비 있음')), amount INTEGER NOT NULL CHECK(amount>=0),
 conditions TEXT NOT NULL, supplies TEXT NOT NULL, caution TEXT NOT NULL,
 manual TEXT NOT NULL DEFAULT 'open' CHECK(manual IN ('open','closed','stopped','cancelled'))
);
CREATE INDEX talk_events ON talk_meetings(event_id,start_date);
CREATE TABLE talk_private (
 post_id INTEGER PRIMARY KEY REFERENCES talk_meetings(post_id), location TEXT NOT NULL,
 instructions TEXT NOT NULL, chat TEXT NOT NULL
);
CREATE TABLE talk_applications (
 post_id INTEGER NOT NULL REFERENCES talk_meetings(post_id), user_id INTEGER NOT NULL REFERENCES users,
 message TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN ('pending','approved','rejected','withdrawn','revoked')),
 created_at TEXT DEFAULT CURRENT_TIMESTAMP, updated_at TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(post_id,user_id)
);
CREATE INDEX talk_seats ON talk_applications(post_id,state);
CREATE INDEX talk_participation ON talk_applications(user_id,state);
CREATE VIEW talk_seat_counts AS SELECT m.*,
 1+(SELECT count(*) FROM talk_applications a WHERE a.post_id=m.post_id AND a.state='approved') AS seats
 FROM talk_meetings m;
CREATE VIEW talk_availability AS SELECT s.*,
 CASE WHEN manual='cancelled' THEN '모집 취소'
 WHEN end_date<>'' AND end_date||' '||coalesce(nullif(end_time,''),'23:59')||':59'<datetime('now','+9 hours') THEN '모임 종료'
 WHEN manual<>'open' OR seats>=capacity OR (deadline<>'' AND deadline<date('now','+9 hours')) THEN '모집 완료'
 WHEN (deadline<>'' AND deadline||' 23:59:59'<=datetime('now','+9 hours','+48 hours')) OR (capacity-seats)*5<=capacity THEN '마감 임박'
 ELSE '모집 중' END AS phase FROM talk_seat_counts s;
CREATE TABLE talk_photos (
 id INTEGER PRIMARY KEY, post_id INTEGER REFERENCES talk_posts, faq_id INTEGER REFERENCES talk_faqs,
 file_path TEXT NOT NULL UNIQUE, position INTEGER NOT NULL,
 CHECK((post_id IS NULL) != (faq_id IS NULL)), UNIQUE(post_id,position), UNIQUE(faq_id,position)
);
CREATE TABLE talk_comments (
 id INTEGER PRIMARY KEY, post_id INTEGER NOT NULL REFERENCES talk_posts, user_id INTEGER NOT NULL REFERENCES users,
 parent_id INTEGER, body TEXT NOT NULL CHECK(length(body) BETWEEN 1 AND 1000),
 status TEXT NOT NULL DEFAULT 'visible' CHECK(status IN ('visible','hidden','deleted')),
 nonce TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP, updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
 UNIQUE(id,post_id), FOREIGN KEY(parent_id,post_id) REFERENCES talk_comments(id,post_id), UNIQUE(user_id,nonce)
);
CREATE INDEX talk_threads ON talk_comments(post_id,parent_id,status);
CREATE INDEX talk_replies ON talk_comments(user_id,id DESC);
CREATE TABLE talk_attachments (
 post_id INTEGER REFERENCES talk_posts, comment_id INTEGER REFERENCES talk_comments,
 place_id INTEGER REFERENCES places ON DELETE CASCADE, best_id INTEGER REFERENCES best_collections ON DELETE CASCADE,
 position INTEGER NOT NULL, CHECK((post_id IS NULL) != (comment_id IS NULL)),
 CHECK((place_id IS NULL) != (best_id IS NULL)), UNIQUE(post_id,place_id), UNIQUE(comment_id,place_id)
);
CREATE TABLE talk_likes (
 post_id INTEGER REFERENCES talk_posts, comment_id INTEGER REFERENCES talk_comments,
 user_id INTEGER NOT NULL REFERENCES users, created_at TEXT DEFAULT CURRENT_TIMESTAMP,
 CHECK((post_id IS NULL) != (comment_id IS NULL)), UNIQUE(post_id,user_id), UNIQUE(comment_id,user_id)
);
CREATE TABLE talk_reports (
 id INTEGER PRIMARY KEY, reporter INTEGER NOT NULL REFERENCES users, target_user INTEGER NOT NULL REFERENCES users,
 target TEXT NOT NULL CHECK(target IN ('board','network','comment','user')), target_id INTEGER NOT NULL,
 reason TEXT NOT NULL, detail TEXT NOT NULL, state TEXT NOT NULL DEFAULT '접수', memo TEXT NOT NULL DEFAULT '',
 created_at TEXT DEFAULT CURRENT_TIMESTAMP, updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
 UNIQUE(reporter,target,target_id), CHECK(reporter<>target_user)
);
CREATE INDEX talk_flags ON talk_reports(target,target_id);
CREATE INDEX talk_history ON talk_reports(target_user,id);
CREATE TABLE talk_blocks (
 user_id INTEGER NOT NULL REFERENCES users, blocked INTEGER NOT NULL REFERENCES users,
 created_at TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(user_id,blocked), CHECK(user_id<>blocked)
);
CREATE TABLE talk_restrictions (
 user_id INTEGER PRIMARY KEY REFERENCES users, mode TEXT NOT NULL CHECK(mode IN ('warn','write','ban')),
 until_day TEXT NOT NULL, updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE talk_notices (
 id INTEGER PRIMARY KEY, section TEXT NOT NULL CHECK(section IN ('all','network','board')),
 title TEXT NOT NULL, body TEXT NOT NULL, pinned INTEGER NOT NULL, published INTEGER NOT NULL,
 start_date TEXT NOT NULL, end_date TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP,
 updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE talk_drafts (
 user_id INTEGER NOT NULL REFERENCES users, section TEXT NOT NULL, post_key INTEGER NOT NULL,
 content TEXT NOT NULL, updated_at TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(user_id,section,post_key)
);
"""


def _migrate_core(database):
    with verified_migration(database, VERSION, "jejuno-before-talk") as conn:
        if conn is None:
            return
        # executescript would commit the enclosing transaction prematurely.
        for statement in DDL.split(";"):
            if statement.strip():
                conn.execute(statement)
        for key, labels in CATEGORIES.items():
            conn.executemany("INSERT INTO talk_categories(section,name,position) VALUES(?,?,?)",
                             [(key, name, i) for i, name in enumerate(labels, 1)])


FAQ_VERSION = "20261224_talk_faq_v2"


def migrate(database):
    _migrate_core(database)
    with verified_migration(database, FAQ_VERSION, "jejuno-before-faq-schema") as conn:
        if conn is None:
            return
        conn.execute("ALTER TABLE talk_faqs ADD COLUMN pin_position INTEGER NOT NULL DEFAULT 0")
        conn.execute("UPDATE talk_faqs SET pin_position=position WHERE pinned=1")
        # Persistent receipts reserve IDs even after deletion. No question/answer is archived here.
        conn.execute("""CREATE TABLE talk_faq_registry (
            id INTEGER PRIMARY KEY, seed_key TEXT UNIQUE, duplicate_of INTEGER,
            review_note TEXT NOT NULL DEFAULT '', registered_at TEXT DEFAULT CURRENT_TIMESTAMP
        )""")
        conn.execute("INSERT INTO talk_faq_registry(id) SELECT id FROM talk_faqs")


def reserve_faq_id(conn, seed_key=None, duplicate_of=None, review_note=""):
    """Called under a write transaction for manual creation and explicit imports."""
    return conn.execute("""INSERT INTO talk_faq_registry(id,seed_key,duplicate_of,review_note)
        SELECT max(coalesce((SELECT max(id) FROM talk_faq_registry),0),
                   coalesce((SELECT max(id) FROM talk_faqs),0))+1, ?,?,?""",
                        (seed_key, duplicate_of, review_note)).lastrowid
