"""End-to-end checks for the existing member, place and operator boundaries."""
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import place_reviews
from test_community import CommunityTest as Base


class ReviewMigrationTest(unittest.TestCase):
    def test_verified_backup_constraints_and_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / 'test.db'
            with closing(sqlite3.connect(db)) as c, c:
                c.executescript("""
                    CREATE TABLE schema_migrations(version TEXT PRIMARY KEY,backup_path TEXT);
                    CREATE TABLE users(id INTEGER PRIMARY KEY,nickname TEXT);
                    CREATE TABLE places(id INTEGER PRIMARY KEY,is_pick INTEGER);
                    INSERT INTO users VALUES(1,'작성자');
                    INSERT INTO places VALUES(1,1);
                """)
                place_reviews.migrate(db)
                path, = c.execute("SELECT backup_path FROM schema_migrations WHERE version=?",
                                  (place_reviews.VERSION,)).fetchone()
                self.assertTrue(Path(path).name.startswith("jejuno-before-place-reviews-"))
                with closing(sqlite3.connect(path)) as backup:
                    self.assertFalse(backup.execute("SELECT 1 FROM sqlite_master WHERE name='place_reviews'").fetchone())
                    for table in ('users','places'):
                        self.assertEqual(c.execute('SELECT * FROM '+table).fetchall(),
                                         backup.execute('SELECT * FROM '+table).fetchall())
                c.execute("PRAGMA foreign_keys=ON")
                sql = "INSERT INTO place_reviews(place_id,user_id,rating,content) VALUES (1,1,?,'좋아요')"
                for rating in (0, 6, 1.5, 'bad', None):
                    with self.assertRaises(sqlite3.IntegrityError):
                        c.execute(sql, (rating,))
                c.execute(sql, (4,))
                with self.assertRaises(sqlite3.IntegrityError):
                    c.execute(sql, (5,))
                c.commit()
                place_reviews.migrate(db)
                self.assertEqual(c.execute("SELECT rating,status FROM place_reviews").fetchall(), [(4,'visible')])
                self.assertEqual(len(list(Path(folder,'backups').glob('*.db'))), 1)


class PlaceReviewsTest(unittest.TestCase):
    setUpClass = classmethod(Base.setUpClass.__func__)
    tearDown = Base.tearDown
    rows, execute, csrf, post, form = Base.rows, Base.execute, Base.csrf, Base.post, Base.form

    def setUp(self):
        Base.setUp(self)
        self.execute("UPDATE users SET nickname='귤나무' WHERE id=1")
        self.execute("INSERT INTO places(name,slug,region,category,category_id,published,is_pick) "
                     "VALUES('테스트 카페','review-cafe','애월','카페',?,1,1)", (self.category['cafe'],))
        self.detail = '/place/review-cafe'
        self.create = '/places/1/reviews'
        self.values = dict(rating='4', content='향이 좋아요.', recommended_menu='말차라떼')

    def send(self, client, path, **data):
        return self.post(client, path, **{**self.values, **data})

    def summary(self, count, average):
        page = self.visitor.get(self.detail)
        self.assertEqual((page.context['review_count'], page.context['review_average']), (count, average))
        place = self.visitor.get('/api/places?view=map').json()[0]
        self.assertEqual((place['review_count'], place['review_average']), (count, average))
        self.assertFalse(set(place) & {'user_id','nickname','rating','content','reviews','username'})
        self.assertTrue(place['is_pick'])
        return page.text

    def test_guest_empty_login_and_internal_destination(self):
        html = self.summary(0, None)
        self.assertIn('아직 리뷰가 없어요.', html)
        self.assertNotIn('class="review-average"', html)
        self.assertNotIn('0.0점', html)
        self.assertIn('로그인하고 리뷰 남기기', html)
        self.assertNotIn('name="rating"', html)
        for path in (self.create, '/reviews/1/edit', '/reviews/1/delete'):
            self.assertEqual(self.visitor.post(path, data=self.values).status_code, 401)
        url = self.visitor.get(self.detail).context['review_login']
        login = self.visitor.get(url)
        self.assertEqual(login.context['next_url'], self.detail+'#reviews')
        response = self.visitor.post('/login', data=dict(username='member', password='community-test-secret',
            csrf_token=login.context['csrf_token'], next=login.context['next_url']), follow_redirects=False)
        self.assertEqual(response.headers['location'], self.detail+'#reviews')
        for path in ('//other.example/', '/place/../#reviews', '/place/bad?x=1#reviews', 'https://example.org'):
            r = self.visitor.get('/login', params={'next':path}, follow_redirects=False)
            self.assertEqual(r.headers['location'], '/account')

    def test_create_duplicate_edit_permissions_and_delete(self):
        before = self.rows('SELECT * FROM places')
        result = self.send(self.member, self.create, user_id='2', status='hidden')
        self.assertEqual(result.headers['location'], self.detail+'#reviews')
        html = self.summary(1, 4.0)
        for text in ('귤나무','향이 좋아요.','추천 메뉴 · <span>말차라떼</span>','4.0','JEJU_KNOW PICK ★'):
            self.assertIn(text, html)
        self.assertNotIn('data-review-edit', html)
        self.assertNotIn('class="review-delete"', html)
        self.assertIn('리뷰가 등록됐어요.', self.member.get(self.detail).text)
        self.send(self.member, self.create, rating='2')
        own = self.member.get(self.detail).text
        self.assertIn('이미 작성한 리뷰가 있습니다.', own)
        self.assertNotIn('내 리뷰 수정하기', own)
        self.assertNotIn('내 리뷰 삭제', own)
        self.assertIn('내가 남긴 리뷰', own)
        self.assertIn('data-review-cancel', own)
        self.assertIn('수정 완료', own)
        self.assertEqual(own.count('향이 좋아요.'), 1)
        self.assertIn(self.detail+'#reviews', self.member.get('/account/reviews').text)
        self.assertNotIn('향이 좋아요.', self.other.get('/account/reviews').text)
        for path in ('/reviews/1/edit','/reviews/1/delete'):
            self.assertEqual(self.send(self.other, path, user_id='1').status_code, 403)
            self.assertEqual(self.member.post(path,data=self.values).status_code, 400)
        self.assertEqual(self.rows('SELECT rating,user_id FROM place_reviews'), [{'rating':4,'user_id':1}])
        self.assertEqual(self.send(self.member, '/reviews/1/edit', rating='5', content='수정 완료').status_code, 303)
        self.assertIn('수정 완료', self.summary(1,5))
        self.assertTrue(self.rows('SELECT id FROM place_reviews WHERE updated_at!=created_at'))
        self.assertEqual(self.post(self.member, '/reviews/1/delete').status_code, 303)
        self.summary(0,None)
        self.assertEqual(before, self.rows('SELECT * FROM places'))

    def test_owner_card_excluded_before_pagination_without_extra_review_queries(self):
        self.send(self.member, self.create)
        for n in range(10):
            uid = self.execute("INSERT INTO users(username,nickname,password_hash) VALUES(?,?,'')",
                               (f'visitor{n}', f'방문자{n}'))
            self.execute("INSERT INTO place_reviews(user_id,place_id,rating,content) VALUES(?,1,5,?)",
                         (uid,f'다른 리뷰 {n}번'))
        queries = []
        connect = sqlite3.connect
        def trace(*args, **kwargs):
            conn = connect(*args, **kwargs)
            conn.set_trace_callback(lambda sql: queries.append(sql) if 'place_reviews' in sql.lower() else None)
            return conn
        with patch('sqlite3.connect', side_effect=trace):
            page = self.member.get(self.detail)
        self.assertEqual(len(queries), 3)
        self.assertEqual(page.context['review_count'], 11)
        self.assertEqual(page.context['review_average'], 4.9)
        self.assertEqual(page.context['reviews_pages'], 1)
        self.assertEqual(len(page.context['reviews']), 10)
        self.assertEqual(page.text.count('향이 좋아요.'), 1)
        self.assertEqual(page.text.count('data-review-edit'), 1)
        self.assertLess(page.text.index('향이 좋아요.'),page.text.index('다른 리뷰 9번'))
        self.assertNotIn('class="review-empty"', page.text)
        self.assertEqual(self.visitor.get(self.detail).context['reviews_pages'], 2)
        self.assertIn('향이 좋아요.', self.visitor.get(self.detail+'?reviews_page=2').text)
        self.post(self.admin,'/admin/reviews/1/hide')
        private = self.member.get(self.detail)
        self.assertIn('관리자가 숨긴 리뷰', private.text)
        self.assertEqual((private.context['review_count'],private.context['review_average']), (10,5.0))
        self.assertNotIn('향이 좋아요.', self.other.get(self.detail).text)

    def test_inline_edit_keeps_invalid_draft_separate_from_saved_card(self):
        self.send(self.member,self.create)
        page = self.member.get(self.detail)
        self.assertIn('class="review-toast"',page.text)
        self.assertIn('aria-live="polite"',page.text)
        self.assertNotIn('class="flash success"',page.text)
        self.assertNotIn('class="review-toast"',self.member.get(self.detail).text)
        invalid = self.send(self.member,'/reviews/1/edit',content='짧',recommended_menu='<img onerror=bad>')
        self.assertEqual(invalid.status_code,400)
        self.assertIn('class="review-error" role="alert"',invalid.text)
        self.assertNotIn('id="review-edit" hidden',invalid.text)
        self.assertIn('향이 좋아요.',invalid.text)
        self.assertIn('&lt;img onerror=bad&gt;',invalid.text)
        self.assertIn('향이 좋아요.', self.visitor.get(self.detail).text)
        self.send(self.member,'/reviews/1/edit',content='두 번째 방문')
        self.assertIn('리뷰가 수정됐어요.',self.member.get(self.detail).text)
        self.post(self.member,'/reviews/1/delete')
        removed = self.member.get(self.detail).text
        self.assertIn('리뷰가 삭제됐어요.',removed)
        self.assertIn('리뷰 남기기',removed)
        self.assertNotIn('data-review-edit',removed)

    def test_validation_category_and_escaping(self):
        self.assertEqual(self.member.post(self.create,data=self.values).status_code,400)
        for payload in [dict(rating=x) for x in ('','0','6','1.5','bad')] + [
                dict(content=x) for x in ('','  ','한','가'*1001)] + [dict(recommended_menu='가'*101)]:
            result = self.send(self.member, self.create, **payload)
            self.assertEqual(result.status_code,400)
            self.assertIn('별점을 선택해주세요.' if 'rating' in payload else '입력해주세요.',result.text)
        self.assertFalse(self.rows('SELECT * FROM place_reviews'))
        for category, subject, sample in [('food','이 식당은','고기국수'),('cafe','이 카페는','말차라떼'),
                                          ('attraction','이곳은','')]:
            self.execute("UPDATE places SET category_id=?", (self.category[category],))
            page = self.member.get(self.detail).text
            self.assertIn(subject+' 어땠나요? 다른 사람에게 알려주세요.',page)
            self.assertEqual('name="recommended_menu"' in page, bool(sample))
            if sample:
                self.assertIn('예: '+sample,page)
        self.assertEqual(self.send(self.member, self.create, content='<script>bad()</script>').status_code,303)
        self.assertEqual(self.rows('SELECT recommended_menu FROM place_reviews')[0]['recommended_menu'],'')
        for client, url in [(self.visitor,self.detail),(self.admin,'/admin/reviews'),(self.member,'/account/reviews')]:
            page = client.get(url).text
            self.assertNotIn('<script>bad()',page)
            self.assertIn('&lt;script&gt;',page)

    def test_moderation_and_only_visible_average(self):
        self.send(self.member, self.create, rating='5')
        self.send(self.other, self.create, rating='4', content='두 번째 리뷰')
        self.execute("INSERT INTO users(username,nickname,password_hash) VALUES('guest3','셋','')")
        self.execute("INSERT INTO place_reviews(place_id,user_id,rating,content) VALUES(1,3,3,'세 번째 리뷰')")
        page = self.summary(3,4.0)
        self.assertLess(page.index('세 번째 리뷰'),page.index('두 번째 리뷰'))
        path = '/admin/reviews/1/'
        for action in ('hide','show','delete'):
            self.assertEqual(self.post(self.other,path+action).status_code,303)
            self.assertEqual(self.admin.post(path+action).status_code,400)
        self.assertEqual(self.post(self.admin,path+'hide').status_code,303)
        self.assertNotIn('향이 좋아요.',self.summary(2,3.5))
        self.assertIn('향이 좋아요.',self.admin.get('/admin/reviews?status=hidden').text)
        self.send(self.member,'/reviews/1/edit',rating='5',content='수정 후 숨김',status='visible')
        self.assertNotIn('수정 후 숨김',self.summary(2,3.5))
        self.execute("INSERT INTO admins(username,password_hash,role) VALUES(?,?,'sub_admin')",('editor',self.password_hash))
        sub = TestClient(self.app)
        self.addCleanup(sub.close)
        sub.post('/admin/login',data=dict(username='editor',password='community-test-secret',
                 csrf_token=self.csrf(sub,'/admin/login')))
        response = sub.post(path+'show',data={'csrf_token':self.csrf(sub,'/admin/reviews')},follow_redirects=False)
        self.assertEqual(response.status_code,303)
        self.assertIn('수정 후 숨김',self.summary(3,4))
        self.assertEqual(self.post(self.admin,path+'delete').status_code,303)
        self.summary(2,3.5)
        self.assertEqual(len(self.rows("SELECT * FROM admin_activity_logs WHERE target_type='장소 리뷰'")),3)

    def test_private_deleted_merged_examples_block_writes_and_limit(self):
        for column in ('published=0','deleted_at=CURRENT_TIMESTAMP','merged_into_id=1','is_example=1'):
            self.execute('UPDATE places SET '+column)
            self.assertEqual(self.send(self.member,self.create).status_code,404)
            self.execute('UPDATE places SET published=1, deleted_at=NULL, merged_into_id=NULL, is_example=0')
        with patch('place_reviews.rate_limited',return_value=True):
            self.assertEqual(self.send(self.member,self.create).status_code,429)
        self.assertFalse(self.rows('SELECT * FROM place_reviews'))

    def test_concurrent_submit_and_hidden_review_after_withdrawal(self):
        duplicate = TestClient(self.app)
        self.addCleanup(duplicate.close)
        duplicate.post('/login',data=dict(username='member',password='community-test-secret',
                       csrf_token=self.csrf(duplicate,'/login')))
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda c: self.send(c,self.create).status_code, [duplicate,self.member]))
        self.assertEqual(results,[303,303])
        self.assertEqual(len(self.rows('SELECT id FROM place_reviews')),1)
        self.post(self.admin,'/admin/reviews/1/hide')
        self.assertNotIn('향이 좋아요.',self.summary(0,None))
        self.assertNotIn('향이 좋아요.',self.other.get(self.detail).text)
        self.execute("UPDATE users SET status='deleted' WHERE id=1")
        self.post(self.admin,'/admin/reviews/1/show')
        html = self.summary(1,4)
        self.assertNotIn('귤나무',html)
        self.assertIn('탈퇴한 사용자',html)

    def test_review_pagination_and_dedicated_admin_permissions(self):
        for number in range(12):
            uid = self.execute("INSERT INTO users(username,nickname,password_hash) VALUES(?,?,'')",
                               (f'reviewer{number}', '회원'))
            self.execute("INSERT INTO place_reviews(user_id,place_id,rating,content) VALUES(?,1,?,?)",
                         (uid, number % 5 + 1, f'리뷰 본문 {number}번'))
        page = self.visitor.get(self.detail)
        self.assertEqual(len(page.context['reviews']),10)
        self.assertIn('리뷰 본문 11번',page.text)
        self.assertIn('리뷰 본문 0번',self.visitor.get(self.detail+'?reviews_page=2').text)
        self.assertEqual(self.send(self.admin,self.create).status_code,401)
        self.assertEqual(self.admin.get('/admin/reviews').context['pagination']['total'],12)
        self.assertEqual(self.member.get('/admin/reviews',follow_redirects=False).status_code,303)

    def test_map_review_queries_do_not_scale_with_place_count(self):
        self.send(self.member, self.create)
        connect = sqlite3.connect
        statements = []
        def traced(*args, **kwargs):
            conn = connect(*args, **kwargs)
            conn.set_trace_callback(lambda sql: statements.append(sql) if 'place_reviews' in sql.lower() else None)
            return conn
        with closing(connect(self.database)) as conn, conn:
            conn.executemany("""INSERT INTO places(name,slug,region,category,category_id,published)
                VALUES('추가',?,'조천','카페',?,1)""", [(f'qa-{i}',self.category['cafe']) for i in range(299)])
        with patch('sqlite3.connect',side_effect=traced):
            rows = self.visitor.get('/api/places?view=map').json()
        self.assertEqual(len(rows),300)
        self.assertEqual(len(statements),1)
        self.assertEqual(sum(p['review_count'] for p in rows),1)
