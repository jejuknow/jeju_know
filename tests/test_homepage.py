import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from app import create_app
from auth_security import hash_password
from home_migrations import VERSION, backup_before_home_migration, migrate_home


class HomepageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ['JEJUNO_SKIP_SEED'] = '1'
        self.database = str(Path(self.tmp.name) / 'home.db')
        self.app = create_app({'TESTING':True, 'DATABASE':self.database, 'SECRET_KEY':'home-test-only'})
        self.client = TestClient(self.app)

    def tearDown(self):
        self.client.close()
        self.tmp.cleanup()

    def execute(self, query, values=()):
        with closing(sqlite3.connect(self.database)) as conn, conn:
            return conn.execute(query, values).lastrowid

    def token(self, path):
        return self.client.get(path).context['csrf_token']

    def insert_news(self, slug, created='2026-10-01 00:00:00', promoted=0, published=1, featured=0, deleted=None):
        return self.execute("INSERT INTO news_posts(slug,title,category,created_at,event_start,event_end,is_promoted,published,is_featured,deleted_at) VALUES (?,?,'행사•축제',?,'2099-12-31','2099-12-31',?,?,?,?)", (slug,slug,created,promoted,published,featured,deleted))

    def login_admin(self):
        self.execute("INSERT INTO admins(username,password_hash,role) VALUES (?,?,'super_admin')",('admin',hash_password('test-admin-password')))
        self.client.post('/admin/login',data={'csrf_token':self.token('/admin/login'),'username':'admin','password':'test-admin-password'})

    def test_same_schedule_uses_creation_order_without_promotion_priority(self):
        self.insert_news('old-featured',featured=1)
        for day in range(2,8):
            self.insert_news(f'normal-{day}',created=f'2026-10-{day:02d}T01:00:00+00:00')
        self.insert_news('promotion',created='2026-01-01 00:00:00',promoted=1)
        self.insert_news('hidden-promotion',promoted=1,published=0)
        self.insert_news('deleted-promotion',promoted=1,deleted='2026-10-08')
        page=self.client.get('/')
        self.assertEqual([item['slug'] for item in page.context['news_items']],
                         [f'normal-{n}' for n in range(7,1,-1)] + ['old-featured','promotion'])
        self.assertEqual(page.text.count('class="news-card '),8)
        self.assertNotIn('hidden-promotion',page.text)
        self.assertNotIn('deleted-promotion',page.text)
        self.assertIn('홍보·제휴',self.client.get('/news/promotion').text)
        self.assertIn('홍보·제휴',self.client.get('/news').text)
        self.execute("UPDATE news_posts SET updated_at='2099-01-01' WHERE slug='normal-2'")
        self.assertEqual(self.client.get('/').context['news_items'][0]['slug'],'normal-7')

    def test_admin_promotion_switch_immediate_and_other_flags_preserved(self):
        self.insert_news('newest',created='2099-01-01 00:00:00')
        self.login_admin()
        token=self.token('/admin/news/new')
        payload={'csrf_token':token,'event_start':'2099-01-01','event_end':'2099-01-02','title':'홍보 테스트','slug':'promoted','category':'행사•축제','published':'1','is_promoted':'1','is_featured':'1','is_sponsored':'1'}
        self.client.post('/admin/news/new',data=payload)
        promoted=self.client.get('/').context['news_items'][0]
        self.assertEqual(promoted['slug'],'promoted')
        self.assertTrue(promoted['is_featured'] and promoted['is_sponsored'] and promoted['is_promoted'])
        edit=self.client.get(f"/admin/news/{promoted['id']}/edit")
        self.assertIn('name="is_promoted" value="1" checked',edit.text)
        self.assertIn('노출 순서는 일정 임박순을 따릅니다.',edit.text)
        self.assertNotIn('목록 우선 노출',edit.text)
        payload.pop('is_promoted')
        self.client.post(f"/admin/news/{promoted['id']}/edit",data=payload)
        self.assertEqual(self.client.get('/').context['news_items'][0]['slug'],'promoted')
        edited=self.client.get('/news/promoted').context['item']
        self.assertFalse(edited['is_promoted'])
        self.assertTrue(edited['is_featured'] and edited['is_sponsored'])
        self.assertEqual(self.client.post('/admin/news/new',data={'is_promoted':'1'}).status_code,400)

    def test_member_cannot_set_or_clear_admin_promotion(self):
        token=self.token('/signup')
        self.client.post('/signup',data={'csrf_token':token,'username':'member','nickname':'회원','password':'Member-secret-2026','password_confirm':'Member-secret-2026'})
        self.client.post('/login',data={'csrf_token':self.token('/login'),'username':'member','password':'Member-secret-2026'})
        payload={'csrf_token':self.token('/issues/new'),'event_start':'2099-01-01','event_end':'2099-01-02','title':'회원 글','category':'행사•축제','is_promoted':'1'}
        from test_images import picture
        payload.update(region='애월',summary='소개')
        created=self.client.post('/issues/new',data=payload,files={'image_0':('p.png',picture(),'image/png')},follow_redirects=False)
        self.assertEqual(created.status_code,303)
        self.assertFalse(self.client.get('/').context['news_items'])
        post=self.client.get('/account/issues').context['items'][0]
        self.assertFalse(post['is_promoted'])
        self.execute('UPDATE news_posts SET is_promoted=1 WHERE id=?',(post['id'],))
        payload.pop('is_promoted')
        edited=self.client.post(f"/issues/{post['id']}/edit",data=payload,follow_redirects=False)
        self.assertEqual(edited.status_code,303)
        self.assertTrue(self.client.get('/account/issues').context['items'][0]['is_promoted'])
        self.assertEqual(self.client.post(f"/admin/news/{post['id']}/edit",data=payload,follow_redirects=False).status_code,303)

    def test_home_structure_hero_links_and_optional_preferences(self):
        page=self.client.get('/')
        positions=[page.text.index(f'id="{identifier}"') for identifier in
                   ('finder','places','new','today','pick','collections','community-title')]
        self.assertEqual(positions,sorted(positions))
        self.assertNotIn('hero-find-cta',page.text)
        self.assertEqual(page.text.count('class="hero-board-card '),4)
        self.assertIn('id="places" hidden',page.text)
        self.assertNotIn('id="places" hidden',self.client.get('/find').text)
        self.assertNotIn('id="places" hidden',self.client.get('/?category=cafe').text)
        self.assertIn('<h1>제주노가 다시 <span>가고 싶은</span> <em>제주 기록</em></h1>',page.text)
        self.assertIn('<span>맛집·카페·행사부터 제주 소식까지.</span> <span>제주노의 추천과 함께 모은 장소 정보를 만나보세요.</span>',page.text)
        self.assertEqual(page.text.count('alt="제주노 JEJU_KNOW"'),2)
        self.assertIn('href="/map?pick=1">JEJU_KNOW PICK 보기',page.text)
        self.assertIn('선택사항',page.text)
        self.assertIn('id="allResultsBtn" href="/places"',page.text)
        self.assertEqual(self.client.get('/places').status_code,200)
        self.assertIn('href="/news"',page.text)
        for path in ('/news','/partnership'):
            html=self.client.get(path).text
            self.assertIn('>EVENT</a>',html)
            self.assertIn('aria-controls="siteNav"',html)
        self.assertEqual(self.client.get('/map').status_code,200)

    def test_event_track_renders_controls_hidden_until_measured(self):
        for count in range(11):
            if count:
                issue = self.insert_news(f'event-{count}')
                self.execute('INSERT INTO images(issue_id,file_path,width,height,byte_size,sort_order) VALUES(?,?,480,320,12,0)',
                             (issue, f'issues/{count:032x}.webp'))
            if count not in (0,1,4,5,6,10):
                continue
            with self.subTest(count=count):
                html = self.client.get('/').text
                self.assertEqual('제주 EVENT를 준비하고 있어요.' in html, count == 0)
                self.assertEqual(html.count('class="news-card-link"'), count)
                self.assertEqual(html.count('대표 포스터" loading="lazy"'), count)
                self.assertEqual(html.count('src="/uploads/issues/'), count)
                self.assertNotIn('is-scrollable',html)
                self.assertEqual('class="home-carousel-controls" hidden' in html, count > 0)
                self.assertEqual('aria-label="이전 EVENT 보기" aria-controls="homeEvents"' in html, count > 0)
                self.assertEqual('aria-label="다음 EVENT 보기" aria-controls="homeEvents"' in html, count > 0)

    def test_new_carousel_renders_all_cards_and_actions_before_js(self):
        for count in range(13):
            if count:
                self.execute("""INSERT INTO places(slug,name,category_id,category,region,new_override,published)
                                VALUES(?,?,(SELECT id FROM categories WHERE slug='cafe'),'카페','애월','show',1)""",
                             (f'cafe-{count}', f'신상 {count}'))
            if count not in (0,1,3,5,8,12):
                continue
            with self.subTest(count=count):
                html = self.client.get('/').text.split('id="new"',1)[1].split('</section>',1)[0]
                self.assertIn('href="/new"',html)
                self.assertEqual('새로 문을 연 제주 장소를 준비하고 있어요.' in html, count == 0)
                self.assertEqual(html.count('href="/place/cafe-'),count)
                self.assertEqual(html.count('href="/map?place=cafe-'),count)
                self.assertEqual('class="home-carousel-controls" hidden' in html, count > 0)
                self.assertEqual('aria-label="이전 NEW 장소 보기" aria-controls="homeNew"' in html, count > 0)
                self.assertEqual('aria-label="다음 NEW 장소 보기" aria-controls="homeNew"' in html, count > 0)

    def test_new_preview_matches_new_page_and_ignores_find_conditions(self):
        for i in range(8):
            self.execute("""INSERT INTO places(slug,name,category_id,category,region,new_override,published)
                            VALUES(?,?,(SELECT id FROM categories WHERE slug='cafe'),'카페','애월',?,?)""",
                         (f'new-{i}',f'신상 {i}','hide' if i==6 else 'show',i!=7))
        listing = self.client.get('/new').context['initial_places']
        self.assertEqual(len(listing),6)
        page = self.client.get('/?category=food')
        self.assertFalse(page.context['initial_places'])
        self.assertEqual([p['slug'] for p in page.context['new_places']],[p['slug'] for p in listing])
        self.assertNotIn('신상 7',page.text)
        self.execute("INSERT OR REPLACE INTO site_settings(key,value) VALUES('home_new','false')")
        self.assertNotIn('id="new"',self.client.get('/').text)


class HomepageMigrationTest(unittest.TestCase):
    def test_backup_preservation_default_zero_and_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'old.db'
            with closing(sqlite3.connect(path)) as conn, conn:
                conn.executescript("CREATE TABLE schema_migrations(version TEXT PRIMARY KEY,backup_path TEXT); CREATE TABLE news_posts(id INTEGER PRIMARY KEY,body TEXT,is_featured INTEGER,is_sponsored INTEGER); INSERT INTO news_posts VALUES(1,'기존 내용',1,0); CREATE TABLE places(id INTEGER PRIMARY KEY,is_pick INTEGER); INSERT INTO places VALUES(1,1); CREATE TABLE users(id INTEGER PRIMARY KEY,nickname TEXT); INSERT INTO users VALUES(1,'보존');")
            backup=backup_before_home_migration(path)
            migrate_home(path,backup)
            with closing(sqlite3.connect(path)) as current, closing(sqlite3.connect(backup)) as before:
                for table in ('news_posts','places','users'):
                    columns=','.join(r[1] for r in before.execute('PRAGMA table_info('+table+')'))
                    self.assertEqual(current.execute('SELECT '+columns+' FROM '+table).fetchall(),before.execute('SELECT * FROM '+table).fetchall())
                self.assertEqual(current.execute('SELECT is_promoted FROM news_posts').fetchone()[0],0)
                self.assertEqual(current.execute('PRAGMA integrity_check').fetchone()[0],'ok')
                self.assertEqual(current.execute('PRAGMA foreign_key_check').fetchall(),[])
            self.assertIsNone(backup_before_home_migration(path))
            migrate_home(path,None)
            with closing(sqlite3.connect(path)) as conn:
                self.assertEqual(conn.execute('SELECT count(*) FROM schema_migrations WHERE version=?',(VERSION,)).fetchone()[0],1)

    def test_backup_failure_stops_all_startup_writes(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'old.db'
            with closing(sqlite3.connect(path)) as conn:
                conn.execute('CREATE TABLE original(id INTEGER)')
            before=path.read_bytes()
            with patch('app.backup_before_home_migration',side_effect=OSError('backup unavailable')):
                with self.assertRaises(OSError):
                    create_app({'TESTING':True,'DATABASE':str(path),'SECRET_KEY':'home-tests'})
            self.assertEqual(path.read_bytes(),before)
