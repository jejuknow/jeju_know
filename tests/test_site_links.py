import json
import re
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import test_community as helpers
from auth_security import hash_password
from site_links import KEY, VERSION, migrate, read_links, valid_url

PATH = '/admin/settings/links'


class SiteLinksTest(unittest.TestCase):
    setUp = helpers.CommunityTest.setUp
    tearDown = helpers.CommunityTest.tearDown
    rows = helpers.CommunityTest.rows
    execute = helpers.CommunityTest.execute
    csrf = helpers.CommunityTest.csrf
    post = helpers.CommunityTest.post

    @classmethod
    def setUpClass(cls): cls.password_hash = hash_password('community-test-secret')

    def current(self):
        return self.admin.get(PATH).context['order_states']['links']

    def update(self, link_id, **changes):
        current = self.current()
        item = next(r for r in current['items'] if r['id'] == link_id)
        fields = {k: ('1' if v else '0') if type(v) is bool else str(v) for k, v in item.items()}
        return self.post(self.admin, f'{PATH}/{link_id}/edit', **{**fields, 'version': current['version'], **changes})

    def switch(self, link_id, field, enabled):
        return self.post(self.admin, f'{PATH}/{link_id}/toggle', version=self.current()['version'],
                         field=field, **{field: '1' if enabled else '0'})

    def nav(self, html, css):
        return (re.search(r'<nav class="' + css + r'"[^>]*>(.*?)</nav>', html, re.S) or [None, ''])[1]

    def test_migration_preserves_actual_settings_and_never_reseeds(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'old.db'
            with closing(sqlite3.connect(path)) as conn, conn:
                conn.executescript('CREATE TABLE site_settings(key TEXT PRIMARY KEY,value TEXT,updated_at TEXT DEFAULT CURRENT_TIMESTAMP); CREATE TABLE schema_migrations(version TEXT PRIMARY KEY,backup_path TEXT); CREATE TABLE places(id INTEGER PRIMARY KEY,name TEXT); INSERT INTO places VALUES(7,"untouched");')
                conn.executemany('INSERT INTO site_settings(key,value) VALUES(?,?)',
                                 [('instagram_url',json.dumps('https://www.instagram.com/existing/')),('openchat_url',json.dumps('https://open.kakao.com/o/existing')),('other',json.dumps('retain'))])
            migrate(path)
            with closing(sqlite3.connect(path)) as conn, conn:
                items = read_links(conn)
                self.assertEqual([r['label'] for r in items],['인스타그램','오픈채팅','광고·제휴','문의하기'])
                self.assertEqual([r['show_header'] for r in items],[True,True,True,False])
                self.assertTrue(all(r['show_footer'] for r in items))
                self.assertEqual(items[0]['url'],'https://www.instagram.com/existing/')
                self.assertEqual(items[1]['url'],'https://open.kakao.com/o/existing')
                backup=conn.execute('SELECT backup_path FROM schema_migrations WHERE version=?',(VERSION,)).fetchone()[0]
                conn.execute('UPDATE site_settings SET value=? WHERE key=?',('[]',KEY))
            migrate(path)
            with closing(sqlite3.connect(path)) as conn:
                self.assertEqual(read_links(conn),[])
                self.assertEqual(conn.execute('SELECT * FROM places').fetchall(),[(7,'untouched')])
                self.assertEqual(conn.execute('SELECT value FROM site_settings WHERE key="other"').fetchone()[0],'"retain"')
            with closing(sqlite3.connect(backup)) as conn:
                self.assertEqual(conn.execute('PRAGMA integrity_check').fetchone()[0],'ok')
                self.assertIsNone(conn.execute('SELECT value FROM site_settings WHERE key=?',(KEY,)).fetchone())

    def test_immediate_public_updates_flags_tabs_and_auth_navigation(self):
        original = self.visitor.get('/').text
        self.assertEqual(re.findall(r'href="([^"]+)"',self.nav(original,'utility-brand')),
                         ['https://www.instagram.com/jeju_know/','https://open.kakao.com/o/gLuLBdVi','/partnership'])
        self.assertIn('/contact', self.nav(original,'footer-brand-links'))
        before_settings=self.rows('SELECT * FROM site_settings WHERE key<>?',(KEY,))
        self.assertEqual(self.update(1,url='https://www.instagram.com/updated/').status_code,303)
        for css in ('utility-brand','footer-brand-links'):
            nav=self.nav(self.visitor.get('/').text,css)
            self.assertIn('https://www.instagram.com/updated/',nav)
            self.assertIn('target="_blank" rel="noopener noreferrer"',nav)
        self.switch(2,'is_active',False)
        self.assertEqual(len(self.current()['items']),4)
        self.assertNotIn('오픈채팅',self.nav(self.visitor.get('/').text,'utility-brand'))
        self.assertNotIn('오픈채팅',self.nav(self.visitor.get('/').text,'footer-brand-links'))
        self.switch(2,'is_active',True)
        self.assertIn('https://open.kakao.com/o/gLuLBdVi',self.nav(self.visitor.get('/').text,'utility-brand'))
        self.switch(2,'show_header',False)
        html=self.visitor.get('/').text
        self.assertNotIn('오픈채팅',self.nav(html,'utility-brand')); self.assertIn('오픈채팅',self.nav(html,'footer-brand-links'))
        self.switch(2,'show_header',True); self.switch(2,'show_footer',False)
        html=self.visitor.get('/').text
        self.assertIn('오픈채팅',self.nav(html,'utility-brand')); self.assertNotIn('오픈채팅',self.nav(html,'footer-brand-links'))
        self.switch(3,'open_new_tab',True)
        self.assertIn('href="/partnership" target="_blank" rel="noopener noreferrer"',self.nav(self.visitor.get('/').text,'utility-brand'))
        self.switch(3,'open_new_tab',False)
        self.assertIn('href="/partnership">',self.nav(self.visitor.get('/').text,'utility-brand'))
        self.assertEqual(self.rows('SELECT * FROM site_settings WHERE key<>?',(KEY,)),before_settings)
        for link_id in range(1,5): self.switch(link_id,'is_active',False)
        html=self.visitor.get('/').text
        self.assertNotIn('class="utility-brand"',html); self.assertNotIn('class="footer-brand-links"',html)
        self.assertIn('href="/login"',html); self.assertIn('href="/signup"',html);self.assertIn('href="/privacy"',html)
        self.assertNotIn('링크가 없습니다',html)

    def test_shared_account_menu_keeps_one_logout_form_and_csrf(self):
        for path in ('/', '/map', '/new', '/best', '/news', '/find', '/account'):
            page = self.member.get(path)
            self.assertEqual(page.text.count('class="utility-account"'), 1, path)
            self.assertEqual(page.text.count('class="utility-brand"'), 1, path)
            self.assertNotIn('mobile-brand-menu', page.text)
            account = self.nav(page.text, 'utility-account')
            self.assertIn('href="/account"', account)
            self.assertNotIn('href="/login"', account)
            self.assertIn('<form method="post" action="/logout">', account)
            self.assertIn('name="csrf_token" value="'+page.context['csrf_token']+'"', account)
        admin = self.admin.get(PATH).text
        self.assertNotIn('id="siteNav"', admin)
        self.assertNotIn('class="member-bar"', admin)
        self.assertNotIn('/static/site-nav.js', admin)

    def test_create_insert_reorder_contiguous_and_stale_write_guard(self):
        old=self.current()
        response=self.post(self.admin,PATH+'/new',version=old['version'],label='추가 안내',url='/contact',link_type='internal',
                           show_header='1',show_footer='1',is_active='1',sort_order='1')
        self.assertEqual(response.status_code,303,response.text)
        current=self.current(); self.assertEqual([r['sort_order'] for r in current['items']],[1,2,3,4,5])
        self.assertEqual(current['items'][0]['label'],'추가 안내');self.assertFalse(current['items'][0]['open_new_tab'])
        stale=self.post(self.admin,PATH+'/1/toggle',version=old['version'],is_active='0')
        self.assertEqual(stale.status_code,409)
        ordered=[r['id'] for r in reversed(current['items'])]
        self.assertEqual(self.post(self.admin,PATH+'/reorder',version=current['version'],ordered_ids=json.dumps(ordered)).status_code,200)
        updated=self.current()
        self.assertEqual([r['id'] for r in updated['items']],ordered)
        self.assertEqual([r['sort_order'] for r in updated['items']],[1,2,3,4,5])
        self.assertEqual(self.post(self.admin,PATH+'/reorder',version=updated['version'],ordered_ids='[1,1,2,3,4]').status_code,400)
        self.switch(1,'is_active',False)
        self.assertEqual([r['sort_order'] for r in self.current()['items']],[1,2,3,4,5])
        log=self.rows("SELECT * FROM admin_activity_logs WHERE action LIKE 'SITE_LINK_%'")
        self.assertTrue({'SITE_LINK_CREATE','SITE_LINK_TOGGLE','SITE_LINK_REORDER'} <= {r['action'] for r in log})
        self.assertTrue(all(r['target_id'] and r['target_name'] and r['actor_username']=='admin' for r in log))

    def test_url_validation_xss_and_form_values_preserved(self):
        bad=['javascript:alert(1)','data:text/html,a','file:///tmp/a','//evil.test','https://user:password@example.com',
             'https://example.com:999999','https://example.com/\nattack','https://example.com\\@evil.test','http://example.com']
        before=self.current()
        for url in bad:
            with self.subTest(url=url): self.assertEqual(self.update(1,url=url).status_code,400)
        for url in ['//evil.test','/\\evil.test','/%2fexample.com','/%252fexample.com','/foo%0d%0aLocation:evil','https://example.com']:
            with self.subTest(url=url): self.assertFalse(valid_url(url,'internal'))
        self.assertTrue(valid_url('/contact?from=footer#form','internal'))
        self.assertEqual(self.current(),before)
        response=self.update(1,label='<script>alert(1)</script>',url='https://example.com/?a=1&b=2')
        self.assertEqual(response.status_code,303)
        html=self.visitor.get('/').text
        self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt;',html); self.assertNotIn('<script>alert(1)</script>',html)
        bad=self.update(1,label='입력 보존',url='javascript:alert(1)')
        self.assertIn('유효한 주소',bad.text);self.assertIn('입력 보존',bad.text)
        self.assertEqual(self.update(1,label='x'*41).status_code,400)

    def test_roles_csrf_and_unrelated_data_preservation(self):
        self.execute("INSERT INTO admins(username,password_hash,role) VALUES(?,?,'sub_admin')",('sub-link',self.password_hash))
        self.other.post('/admin/login',data={'csrf_token':self.csrf(self.other,'/admin/login'),'username':'sub-link','password':'community-test-secret'})
        self.assertNotIn('사이트 링크 관리',self.other.get('/admin').text)
        for path in (PATH,PATH+'/new',PATH+'/1/edit'):
            self.assertEqual(self.other.get(path,follow_redirects=False).status_code,403)
            self.assertEqual(self.member.get(path,follow_redirects=False).status_code,303)
        before=self.current()
        for path in (PATH+'/new',PATH+'/1/edit',PATH+'/1/toggle',PATH+'/reorder'):
            self.assertEqual(self.other.post(path,data={},follow_redirects=False).status_code,403)
            self.assertEqual(self.admin.post(path,data={},follow_redirects=False).status_code,400)
        self.assertEqual(before,self.current())
        tables=('places','news_posts','collections','collection_places','users','categories')
        # Existing tables are compared byte-for-byte through SQL rows after settings writes.
        tables=tuple(t for t in tables if self.rows("SELECT name FROM sqlite_master WHERE type='table' AND name=?",(t,)))
        snapshot={t:self.rows('SELECT * FROM '+t) for t in tables}
        self.update(1,label='Instagram 변경')
        self.assertEqual(snapshot,{t:self.rows('SELECT * FROM '+t) for t in tables})

    def test_shared_layout_routes_and_seo_unchanged(self):
        self.execute("INSERT INTO places(name,slug,category,category_id,region,published) VALUES ('공개 장소','nav-place','카페',?,'애월',1)",(self.category['cafe'],))
        self.execute("INSERT INTO news_posts(slug,title,category,published,approval_status,event_start,event_end) VALUES ('nav-event','공개 EVENT','행사•축제',1,'approved','2099-01-01','2099-01-02')")
        self.execute("INSERT INTO best_collections(slug,title,published) VALUES ('nav-best','공개 BEST',1)")
        routes=('/', '/find','/new','/news','/map','/best','/partnership','/contact','/login','/signup',
                '/place/nav-place','/news/nav-event','/best/nav-best')
        before={url:self.visitor.get(url).text for url in routes}
        self.update(1,label='공통 링크 점검',url='https://www.instagram.com/new/')
        for url in routes:
            response=self.visitor.get(url); self.assertEqual(response.status_code,200,url)
            self.assertIn('공통 링크 점검',self.nav(response.text,'utility-brand'),url)
            self.assertEqual(response.text.count('class="utility-brand"'),1,url)
            if url!='/map': self.assertIn('공통 링크 점검',self.nav(response.text,'footer-brand-links'))
            for pattern in (r'<title>.*?</title>',r'<meta (?:name="description"|property="og:[^"]+")[^>]*>',
                            r'<link rel="canonical"[^>]*>',r'<script type="application/ld\+json">.*?</script>'):
                self.assertEqual(re.findall(pattern,response.text,re.S),re.findall(pattern,before[url],re.S),url)
