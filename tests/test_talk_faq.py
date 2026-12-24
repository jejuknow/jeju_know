"""FAQ checks use a disposable SQLite database and the real TALK routes."""
import sqlite3
import unittest
from collections import Counter
from contextlib import closing

import test_community
from talk.faq_seed import content, run, VERSION
from talk.schema import migrate, _migrate_core, FAQ_VERSION


ADMIN = "/admin/talk/faq"
PUBLIC = "/talk/faq"


class FaqTest(unittest.TestCase):
    base = test_community.CommunityTest
    setUpClass = classmethod(base.setUpClass.__func__)
    setUp, tearDown = base.setUp, base.tearDown
    rows, execute, csrf, post = base.rows, base.execute, base.csrf, base.post

    def import_faq(self):
        return run(self.database, apply=True)

    def values(self, **changes):
        return dict(dict(category_id=1, question="질문", answer="답변", position=4,
                         pin_position=2, published="on"), **changes)

    def test_preview_seed_and_backup(self):
        self.assertIn("이용안내를 준비하고", self.visitor.get(PUBLIC).text)
        preview = run(self.database)
        self.assertEqual(self.rows("SELECT id FROM talk_faqs"), [])
        self.assertEqual(Counter(r["state"] for r in preview), {"공개": 24, "비공개 검토": 6})
        self.assertEqual(self.import_faq(), preview)
        registered = self.rows("""SELECT f.*,r.seed_key,k.name FROM talk_faqs f JOIN talk_faq_registry r ON r.id=f.id
                                  JOIN talk_categories k ON k.id=f.category_id ORDER BY f.position""")
        self.assertEqual(Counter(r["name"] for r in registered),
                         {"서비스 이용":8,"장소 등록":6,"이벤트":5,"회원":5,"광고·제휴":3,"기타":3})
        for item, saved in zip(content(), registered):
            for key in ("question","answer","seed_key","pin_position","position"):
                self.assertEqual(saved[key],item[key])
            self.assertEqual(saved["published"],int(not item["review_note"]))
        self.assertEqual([r["id"] for r in self.visitor.get(PUBLIC).context["questions"]][:5],[1,5,6,9,25])
        self.assertTrue(all(r["state"]=="이력 제외" for r in self.import_faq()))
        path = self.rows("SELECT backup_path FROM schema_migrations WHERE version=?", (VERSION,))[0]["backup_path"]
        with closing(sqlite3.connect(path)) as backup:
            self.assertEqual(backup.execute("SELECT count(*) FROM talk_faqs").fetchone()[0], 0)
            self.assertEqual(backup.execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_upgrade_v1_and_keep_previous_question(self):
        from pathlib import Path
        db = Path(self.tmp.name)/"earlier.db"
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute("CREATE TABLE schema_migrations(version TEXT PRIMARY KEY,backup_path TEXT)")
        _migrate_core(db)
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute("UPDATE talk_categories SET id=99 WHERE id=1")
            conn.execute("""INSERT INTO talk_faqs(question,answer,category_id,pinned,published,position)
                            VALUES(?, '기존 운영자 답변',99,1,0,37)""", (content()[0]["question"].lower().replace(" ", "   "),))
        self.assertEqual(run(db)[0]["state"],"동일 질문 제외")
        migrate(db)
        results = run(db,apply=True)
        self.assertEqual(Counter(x["state"] for x in results),{"공개":23,"비공개 검토":6,"동일 질문 제외":1})
        migrate(db)
        with closing(sqlite3.connect(db)) as conn, conn:
            self.assertEqual(conn.execute("SELECT answer,published,position,pin_position FROM talk_faqs WHERE id=1").fetchone(),
                             ("기존 운영자 답변",0,37,37))
            self.assertEqual(conn.execute("SELECT count(*) FROM talk_faqs WHERE category_id=99").fetchone()[0],8)
            self.assertEqual(conn.execute("SELECT count(*) FROM schema_migrations WHERE version=?",(FAQ_VERSION,)).fetchone()[0],1)
            conn.execute("DELETE FROM talk_faqs WHERE id=1")
        self.assertTrue(all(x["state"]=="이력 제외" for x in run(db,apply=True)))

    def test_import_rolls_back_on_error(self):
        self.execute("""CREATE TRIGGER fail_import BEFORE INSERT ON talk_faqs WHEN NEW.position=16
                        BEGIN SELECT RAISE(ABORT,'fail halfway'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.import_faq()
        for table in ("talk_faqs","talk_faq_registry"):
            self.assertFalse(self.rows("SELECT id FROM "+table))
        self.assertFalse(self.rows("SELECT version FROM schema_migrations WHERE version=?", (VERSION,)))
        self.execute("DROP TRIGGER fail_import")
        self.execute("UPDATE talk_categories SET active=0 WHERE id=6")
        with self.assertRaises(ValueError):
            self.import_faq()
        self.assertFalse(self.rows("SELECT id FROM talk_faqs"))

    def test_search_seo_links_and_privacy(self):
        self.import_faq()
        page = self.visitor.get(PUBLIC)
        self.assertIn("자주 묻는 질문 및 이용안내 | 제주노 JEJU_KNOW",page.text)
        self.assertIn("제주노의 맛집·카페 검색, 장소 등록",page.text)
        self.assertIn("https://www.jeju-know.com/talk/faq",page.text)
        for link in ["/find","/new","/news","/map","/best","/talk","/account","/contact","/privacy",
                     "https://www.instagram.com/jeju_know/","https://open.kakao.com/o/"]:
            self.assertIn('href="'+link,page.text)
        self.assertEqual(len(page.context["questions"]),24)
        for raw in content():
            if raw["review_note"]:
                self.assertNotIn(raw["question"],page.text)
                self.assertNotIn(raw["review_note"],page.text)
                self.assertEqual(self.visitor.get(PUBLIC+"/"+str(raw["position"])).status_code,404)
        filter_page = self.visitor.get(PUBLIC,params={"category":1,"q":"  jEjU_knOw  "})
        self.assertEqual(len(filter_page.context["questions"]),1)
        self.assertIn("<mark>JEJU_KNOW</mark>", filter_page.text)
        body = self.visitor.get(PUBLIC, params={"q":"공간의    분위기", "category":1})
        self.assertIn("<mark>공간의 분위기</mark>",body.text)
        across = self.visitor.get(PUBLIC,params={"q":"find : 지역"})
        self.assertIn('href="/find"><mark>FIND</mark></a><mark> : 지역</mark>',across.text)
        self.assertIn('target="_blank" rel="noopener noreferrer"',page.text)
        result = self.visitor.get(PUBLIC,params={"q":"가오픈"})
        self.assertIn("검색 결과가 없어요.",result.text)
        self.assertEqual(len(result.context["questions"]),0)
        self.assertNotIn("가오픈 중인 매장",result.text)
        self.assertNotIn("/talk/faq/12</loc>",self.visitor.get("/sitemap.xml").text)
        detail = self.visitor.get(PUBLIC+"/4")
        self.assertIn('id="faq-4"',detail.text)
        self.assertIn('aria-expanded="true"',detail.text)
        self.assertIn("- FIND",detail.context["questions"][0]["answer"])
        self.assertEqual(self.visitor.get(PUBLIC,params={"q":"%_"}).context["questions"],[])

    def test_editor_preview_secure_and_durable(self):
        self.import_faq()
        values = self.values(id=30,question="저장할 질문",answer="<script>악성</script>  이용약관")
        token = self.csrf(self.admin,ADMIN)
        for action in ("preview","save","publish","hide","up","down","delete"):
            for actor in (self.member,self.visitor):
                r = actor.post(ADMIN,data=dict(values,action=action),follow_redirects=False)
                self.assertIn(r.status_code,(303,403))
            self.assertEqual(self.admin.post(ADMIN,data=dict(values,action=action)).status_code,403)
        preview = self.admin.post(ADMIN,data=dict(values,action="preview",csrf_token=token))
        self.assertIn("&lt;script&gt;",preview.text)
        self.assertIn('href="/terms"',preview.text)
        self.assertNotIn("저장할 질문", self.visitor.get(PUBLIC).text)
        self.assertEqual(self.post(self.admin,ADMIN,**values).status_code,303)
        self.assertEqual(self.post(self.admin,ADMIN,action="delete",id=29).status_code,303)
        migrate(self.database)
        self.import_faq()
        page = self.visitor.get(PUBLIC,params={"q":"<script>"})
        self.assertIn("<mark>&lt;script&gt;</mark>",page.text)
        self.assertIn("저장할 질문",page.text)
        from app import create_app
        from fastapi.testclient import TestClient
        with TestClient(create_app(self.config)) as restarted:
            self.assertIn("저장할 질문",restarted.get(PUBLIC).text)
            self.assertEqual(restarted.get(PUBLIC+"/29").status_code,404)
        self.assertEqual(len(self.rows("SELECT * FROM talk_faqs")),29)
        self.assertFalse(self.rows("SELECT * FROM talk_faqs WHERE id=29"))
        self.assertEqual(self.post(self.admin,ADMIN,action="delete",id=30).status_code,303)
        self.assertEqual(self.post(self.admin,ADMIN,**self.values()).status_code,303)
        self.assertEqual(self.visitor.get(PUBLIC+"/30").status_code,404)
        self.assertEqual(self.post(self.admin,ADMIN,**self.values()).status_code,409)

    def test_admin_filters_bulk_and_order(self):
        self.import_faq()
        def order():
            return [x["id"] for x in self.visitor.get(PUBLIC).context["questions"]]
        self.assertEqual(self.post(self.admin,ADMIN,action="down",id=1).status_code,303)
        self.assertEqual(order()[:2],[5,1])
        self.assertEqual(self.rows("SELECT position FROM talk_faqs WHERE id=1")[0]["position"],1)
        self.assertEqual(self.post(self.admin,ADMIN,action="up",id=3).status_code,303)
        self.assertEqual(order()[5:7],[3,2])
        self.assertEqual(self.post(self.admin,ADMIN,action="hide",selected=[1,999]).status_code,409)
        self.assertIn(1,order())
        self.assertEqual(self.post(self.admin,ADMIN,action="hide",selected=[1,5]).status_code,303)
        self.assertEqual(order()[0],6)
        self.assertEqual(self.visitor.get(PUBLIC+"/1").status_code,404)
        response = self.admin.get(ADMIN,params=dict(q="방문한",pinned="1",published="0",category=1))
        self.assertEqual([x["id"] for x in response.context["rows"]],[5,1])
        self.assertEqual(response.context["stats"]["public"],22)
        self.assertEqual(self.post(self.admin,ADMIN,action="publish",selected=[1,5]).status_code,303)
        self.assertEqual(order()[:2],[5,1])

    def test_category_change_rank_ties_and_hidden_links(self):
        for i in range(3):
            self.assertEqual(self.post(self.admin,ADMIN,**self.values(question=f"제주 {i}")).status_code,303)
        self.assertEqual(self.post(self.admin,ADMIN,id=3,action="up").status_code,303)
        self.assertEqual([r["id"] for r in self.visitor.get(PUBLIC).context["questions"]],[1,3,2])
        item = self.values(question="비공개 질문", answer="단독 비공개 본문", category_id=5, pinned="1", pin_position=1)
        item.pop("published")
        self.post(self.admin,ADMIN,id=1,**item)
        response = self.visitor.get(PUBLIC,params={"category":5})
        self.assertEqual(response.context["questions"],[])
        self.assertNotIn("비공개 질문",response.text)
        page = self.visitor.get(PUBLIC+"/1")
        self.assertEqual(page.status_code,404)
        self.assertNotIn("단독 비공개 본문",page.text)
        self.assertNotIn("비공개 질문",page.text)
        self.assertEqual(self.admin.get(ADMIN,params={"category":5,"pinned":1,"published":0}).context["pagination"]["total"],1)

    def test_link_settings_and_escaped_user_content(self):
        import json
        self.import_faq()
        self.assertIn('href="https://open.kakao.com/o/',self.visitor.get(PUBLIC+"/30").text)
        links = json.loads(self.rows("SELECT value FROM site_settings WHERE key='site_links'")[0]["value"])
        for row in links:
            if row["label"] == "오픈채팅":
                row["url"] = "https://open.kakao.com/o/changed"
        self.execute("UPDATE site_settings SET value=? WHERE key='site_links'",(json.dumps(links),))
        self.assertIn('href="https://open.kakao.com/o/changed"',self.visitor.get(PUBLIC+"/30").text)
        self.execute("UPDATE site_settings SET value='[]' WHERE key='site_links'")
        self.assertNotIn("https://open.kakao.com/",self.visitor.get(PUBLIC+"/30").text)
        item = self.values(question='제목 <img src=x onerror=alert()>',answer='</a><script>TEST</script> MAP')
        self.assertEqual(self.post(self.admin,ADMIN,**item).status_code,303)
        page = self.visitor.get(PUBLIC,params={"q":"<img"})
        self.assertNotIn('<img src=x',page.text)
        self.assertIn('<mark>&lt;img</mark>',page.text)
        self.assertIn('&lt;script&gt;TEST&lt;/script&gt;',page.text)
