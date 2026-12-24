"""Integration tests run against a disposable database and real session middleware."""
import sqlite3
from contextlib import closing
from pathlib import Path
import unittest
from unittest.mock import patch

import test_community
from talk.schema import VERSION, migrate


class TalkTest(unittest.TestCase):
    base = test_community.CommunityTest
    setUpClass = classmethod(base.setUpClass.__func__)
    setUp, tearDown = base.setUp, base.tearDown
    rows, execute, csrf, post = base.rows, base.execute, base.csrf, base.post

    def test_backup_and_faq(self):
        migrate(self.database)
        receipts = self.rows("SELECT backup_path FROM schema_migrations WHERE version=?", (VERSION,))
        self.assertEqual(len(receipts), 1)
        with closing(sqlite3.connect(Path(receipts[0]["backup_path"]))) as c:
            self.assertEqual(c.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertFalse(c.execute("SELECT 1 FROM sqlite_master WHERE name='talk_posts'").fetchone())
        path = "/admin/talk/faq"
        values = dict(question="이용 방법", answer="검색어\n<script>test</script>", category_id=1, position=3,
                      published="on", link="/contact")
        self.assertNotEqual(self.post(self.member, path, **values).status_code, 200)
        self.assertEqual(self.rows("SELECT * FROM talk_faqs"), [])
        self.assertEqual(self.post(self.admin, path, **values).status_code, 303)
        self.assertIn("이용 방법", self.admin.get(path).text)
        self.assertIn("&lt;script&gt;", self.visitor.get("/talk/faq?q=검색어").text)
        self.assertIn("open", self.visitor.get("/talk/faq/1").text)
        self.post(self.admin, path, **dict(values, question="상단", pinned="1"))
        html = self.visitor.get("/talk/faq").text
        self.assertLess(html.index("상단"), html.index("이용 방법"))
        values.pop("published")
        self.post(self.admin, path, id=1, **dict(values, question="숨김"))
        self.assertEqual(self.visitor.get("/talk/faq/1").status_code, 404)
        self.assertEqual(self.post(self.admin, path, id=1, action="delete").status_code, 303)
        self.assertEqual(len(self.rows("SELECT * FROM talk_faqs")), 1)

    def board(self, title="오늘 한림", **kw):
        return self.post(self.member, "/talk/board/write", category_id=7, region="한림", body="산책하기", title=title, **kw)

    def test_discussion(self):
        self.assertEqual(self.visitor.get("/talk").status_code, 200)
        self.assertIn("/login?next=", self.visitor.get("/talk/board/write", follow_redirects=False).headers["location"])
        self.assertEqual(self.visitor.post("/talk/board/write").status_code, 401)
        self.assertEqual(self.member.post("/talk/board/write").status_code, 403)
        self.assertEqual(self.board("가"*61).status_code,400)
        self.assertEqual(self.board(nonce="abc").status_code,303)
        self.board(nonce="abc")
        path = "/talk/board/1"
        self.assertEqual(len(self.rows("SELECT * FROM talk_posts")),1)
        self.assertIn("산책하기",self.visitor.get(path).text)
        self.assertEqual(self.other.get(path+"/edit").status_code,403)
        for suffix in ("/edit","/delete"):
            self.assertEqual(self.post(self.other,path+suffix).status_code,403)
        self.assertEqual(self.post(self.member,path+"/edit",title="오늘",body="한림 카페",region="한림",category_id=7).status_code,303)
        for like in ("1","1","0","1"):
            self.assertEqual(self.post(self.other,path+"/like", liked=like).status_code,303)
            self.assertEqual(len(self.rows("SELECT * FROM talk_likes")),int(like))
        self.post(self.other,path+"/comment",body="원댓글")
        self.post(self.member,path+"/comment",body="답글",comment=1)
        self.assertEqual(self.post(self.member,path+"/comment",body="3단계",comment=2).status_code,400)
        self.assertEqual(self.post(self.other,path+"/like",comment=2,liked=1).status_code,303)
        self.assertEqual(self.post(self.member,path+"/revise",comment=1,body="다른 사람").status_code,403)
        self.post(self.other,path+"/revise",comment=1,body="새댓글")
        self.assertIn("새댓글",self.visitor.get(path).text)
        self.post(self.other,path+"/delete",comment=1)
        html = self.visitor.get(path).text
        self.assertIn("삭제된 댓글",html)
        self.assertIn("답글",html)
        search = self.visitor.get("/talk/board?q=카페&region=한림&category=7&sort=popular")
        self.assertEqual(len(search.context["rows"]),1)
        self.assertEqual(len(self.visitor.get("/talk/board?q=카페&region=조천").context["rows"]),0)
        self.post(self.member,path+"/delete")
        self.assertEqual(self.visitor.get(path).status_code,404)

    def test_moderation(self):
        self.board()
        path="/talk/board/1"
        self.assertEqual(self.post(self.other,path+"/report",reason="기타",detail="기밀").status_code,303)
        self.assertEqual(self.post(self.other,path+"/report",reason="허위 정보").status_code,409)
        for section in ("board","comments","users","reports","categories","notices","network"):
            self.assertEqual(self.admin.get("/admin/talk/"+section).status_code,200)
        self.assertIn("기밀",self.admin.get("/admin/talk/reports").text)
        self.post(self.admin,"/admin/talk/reports",id=1,action="처리 완료",memo="처리기록")
        self.assertNotIn("처리기록",self.member.get(path).text)
        self.assertEqual(self.post(self.admin,"/admin/talk/board",id=1,action="hide").status_code,303)
        self.assertEqual(self.visitor.get(path).status_code,404)
        self.post(self.admin,"/admin/talk/board",id=1,action="show")
        self.post(self.admin,"/admin/talk/users",id=2,action="ban")
        self.assertEqual(self.post(self.other,path+"/comment",body="안녕").status_code,403)
        self.post(self.admin,"/admin/talk/users",id=2,action="clear")
        self.assertEqual(self.post(self.other,path+"/block").status_code,303)
        self.assertEqual(self.other.get(path).status_code,404)
        self.assertEqual(self.visitor.get(path).status_code,200)
        self.assertEqual(self.other.get("/talk/board").context["rows"],[])

    def test_photos_and_links(self):
        import io
        from PIL import Image
        from app import create_app
        from fastapi.testclient import TestClient
        self.execute("INSERT INTO places(name,slug,region,category,category_id,published) VALUES('한라커피','hallac','한림','카페',?,1)", (self.category['cafe'],))
        image = io.BytesIO()
        Image.new('RGB',(30,40),'red').save(image,format='JPEG')
        path = "/talk/board/write"
        for n in (1,5):
            r=self.member.post(path, data=dict(title="포토",body="내용",category_id=7,places=1,csrf_token=self.csrf(self.member)),
                files=[("photos",("test.jpg",image.getvalue(),"image/jpeg"))]*n)
            self.assertEqual(r.status_code,200)
            self.assertEqual(len(r.context["gallery"]["images"]),n-1)
            self.assertIn("한라커피",r.text)
        url = r.context["post"]["cover"]
        self.execute("UPDATE places SET published=0")
        self.assertNotIn("한라커피", self.visitor.get("/talk/board/2").text)
        self.assertEqual(self.board(places=1).status_code,400)
        with TestClient(create_app(self.config)) as client:
            self.assertEqual(client.get(url).status_code,200)
            self.assertIn(url,client.get("/talk/board/2").text)
        self.post(self.admin,"/admin/talk/board",id=2,action="hide")
        self.assertEqual(self.visitor.get(url).status_code,404)

    def network(self, **changes):
        form=dict(title="서쪽 오름 산책",category_id=13,region="애월",kind="일회성 모임",cost="무료",
                  body="함께 걸어요",capacity=2,start_date="2099-11-09",start_time="10:00",end_time="12:00",
                  location="승인 전용 집결지",instructions="승인 전용 안내",chat="https://open.kakao.com/o/secret123",agree="yes")
        return self.post(self.member, "/talk/network/write",**{**form,**changes})

    @patch.dict("os.environ", TALK_PUBLISH_LIMIT="12")
    def test_meetings(self):
        self.assertEqual(self.member.get("/talk/network/write").status_code,200)
        for bad in (dict(chat="https://open.kakao.com.example.org/o/abc"),dict(end_time="09:00"),dict(capacity=1),
                    dict(kind="정기 모임"),dict(cost="참가비 있음")):
            self.assertEqual(self.network(**bad).status_code,400)
        for overrides in ({},dict(kind="정기 모임",cycle="매주 토요일",end_date="2099-12-01"),
                          dict(kind="상시 모집",undecided=1,cost="참가비 있음",amount=1000)):
            self.assertEqual(self.network(**overrides).status_code,303)
        self.assertEqual(len(self.visitor.get("/talk/network").context["rows"]),3)
        path="/talk/network/1"
        def privacy(client):
            html=client.get(path).text
            for value in ("승인 전용 집결지","승인 전용 안내","secret123"):
                self.assertNotIn(value,html)
        privacy(self.visitor)
        self.assertEqual(self.post(self.member,path+"/apply",message="개설자").status_code,403)
        def apply():
            return self.post(self.other,path+"/apply",message="비공개 신청서").status_code
        self.assertEqual(apply(),303)
        self.assertEqual(apply(),409)
        privacy(self.other)
        self.assertNotIn("비공개 신청서",self.admin.get(path).text)
        self.assertIn("비공개 신청서",self.member.get(path).text)
        self.assertEqual(self.post(self.other,path+"/approve",applicant=2).status_code,403)
        self.post(self.other,path+"/withdraw")
        self.assertEqual(apply(),303)
        self.assertEqual(self.post(self.member,path+"/approve",applicant=2).status_code,303)
        self.assertIn("secret123",self.other.get(path).text)
        privacy(self.visitor)
        self.assertEqual(len(self.visitor.get("/talk/network").context["rows"]),2)
        self.assertEqual(self.visitor.get(path).context["post"]["phase"],"모집 완료")
        self.post(self.other,path+"/withdraw")
        privacy(self.other)
        self.assertEqual(self.visitor.get(path).context["post"]["phase"],"모집 중")
        self.assertEqual(apply(),303)
        self.post(self.member,path+"/approve",applicant=2)
        self.post(self.member,path+"/close")
        self.post(self.member,path+"/revoke",applicant=2)
        privacy(self.other)
        self.assertEqual(self.visitor.get(path).context["post"]["phase"],"모집 완료")
        self.post(self.member,path+"/reopen")
        self.assertEqual(self.visitor.get(path).context["post"]["phase"],"모집 중")
        self.post(self.admin,"/admin/talk/network",action="stopped",id=1)
        self.assertEqual(self.post(self.member,path+"/reopen").status_code,403)
        self.post(self.member,path+"/cancel")
        self.assertEqual(self.visitor.get(path).context["post"]["phase"],"모집 취소")
        self.post(self.other,"/talk/network/2/apply",message="한라")
        self.assertEqual(self.post(self.member,"/talk/network/2/reject",applicant=2).status_code,303)
        self.assertEqual(self.other.get("/talk/network/2").context["state"],"rejected")

    def test_concurrent_seats_and_likes(self):
        from concurrent.futures import ThreadPoolExecutor
        self.network()
        self.execute("INSERT INTO users(username,password_hash,nickname) VALUES('third','x','세번째')")
        for i in (2,3):
            self.execute("INSERT INTO talk_applications(post_id,user_id,state,message) VALUES(1,?,'pending','안녕하세요')",(i,))
        csrf=self.csrf(self.member)
        def submit(action,i):
            return self.member.post("/talk/network/1/"+action, data=dict(csrf_token=csrf,applicant=i,liked=1),follow_redirects=False).status_code
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sorted(pool.map(lambda i:submit("approve",i),(2,3))),[303,409])
            self.assertEqual(list(pool.map(lambda i:submit("like",i),(2,3))),[303,303])
        self.assertEqual(self.rows("SELECT seats FROM talk_availability")[0]["seats"],2)
        self.assertEqual(len(self.rows("SELECT * FROM talk_likes")),1)

    def test_event_drafts_account_and_search(self):
        self.execute("""INSERT INTO news_posts(title,slug,category,event_start,event_end,venue,region,published,approval_status)
                        VALUES('가을 행사','autumn','행사•축제','2099-11-01','2099-11-10','마을 광장','한림',1,'approved')""")
        self.assertIn("함께 갈 사람 찾기",self.visitor.get("/news/autumn").text)
        self.assertIn("마을 광장",self.member.get("/talk/network/write?event=1").text)
        self.assertEqual(self.network(event=1,start_date="2099-11-11").status_code,400)
        self.assertEqual(self.network(event=1).status_code,303)
        self.assertEqual(len(self.visitor.get("/talk/network?event=1&date=2099-11-09&kind=일회성 모임&cost=무료").context["rows"]),1)
        self.assertIn("가을 행사",self.visitor.get("/talk/network/1").text)
        self.assertEqual(self.post(self.other,"/talk/network/1/apply",message="소개").status_code,303)
        self.assertIn("승인 대기",self.other.get("/account/talk?tab=applied").text)
        self.post(self.member,"/talk/network/1/approve",applicant=2)
        self.assertIn("모임 정보 확인하기",self.other.get("/account/talk?tab=joined").text)
        self.assertNotIn("승인 전용 집결지",self.other.get("/account/talk?tab=joined").text)
        self.assertIn("승인 전용 집결지",self.member.get("/talk/network/1/edit").text)
        self.assertEqual(self.other.get("/talk/network/1/edit").status_code,403)
        self.assertEqual(self.visitor.get("/account/talk", follow_redirects=False).status_code,303)
        self.assertEqual(self.post(self.member,"/talk/board/write",action="draft",title="only-me").status_code,200)
        for client,expected in [(self.other,False),(self.member,True)]:
            result=client.get("/talk/board/write")
            self.assertEqual("only-me" in result.text,expected)
            self.assertIn("noindex",result.headers["X-Robots-Tag"])
        self.board()
        self.assertNotIn("only-me",self.member.get("/talk/board/write").text)
        self.post(self.other,"/talk/board/2/comment",body="안녕")
        for tab in ("posts","comments","host","applied","joined","past","blocks"):
            self.assertEqual(self.member.get("/account/talk?tab="+tab).status_code,200)
        self.assertIn("안녕",self.other.get("/account/talk?tab=comments").text)
        self.post(self.other,"/talk/board/2/block")
        self.assertIn("차단 해제",self.other.get("/account/talk?tab=blocks").text)
        self.assertEqual(self.rows("SELECT state FROM talk_applications")[0]["state"],"approved")
        self.post(self.other,"/account/talk/unblock",id=1)
        self.assertEqual(self.other.get("/talk/board/2").status_code,200)
        self.execute("UPDATE news_posts SET published=0")
        self.assertNotIn("가을 행사",self.visitor.get("/talk/network/1").text)
        self.post(self.member,"/account/delete",current_password="community-test-secret",confirm_delete="yes")
        self.assertIn("탈퇴한 사용자",self.visitor.get("/talk/board/2").text)
        self.assertEqual(self.visitor.get("/talk/network/1").context["post"]["phase"],"모집 취소")

    def test_admin_extended(self):
        self.post(self.admin,"/admin/talk/categories",name="나들이",section="board",active="1",position=0)
        self.assertIn("나들이", self.member.get("/talk/board/write").text)
        self.post(self.admin,"/admin/talk/categories",name="나들이",section="board",id=21,position=0)
        self.assertNotIn("나들이", self.member.get("/talk/board/write").text)
        self.post(self.admin,"/admin/talk/notices",section="all",title="안내 공지",body="새 소식",published=1,pinned=1)
        self.assertIn("안내 공지",self.visitor.get("/talk/network").text)
        self.assertEqual(self.post(self.admin,"/admin/talk/faq",question="a",answer="b",link="javascript:alert()",category_id=1,position=1).status_code,400)
        self.board()
        self.post(self.other,"/talk/board/1/comment",body="댓글내용")
        self.post(self.member,"/talk/board/1/report",reason="도배 및 스팸",comment=1)
        self.assertIn("댓글내용",self.admin.get("/admin/talk/comments?flagged=yes").text)
        for action,number in (("hide",0),("show",1),("delete",0)):
            self.post(self.admin,"/admin/talk/comments",id=1,action=action)
            self.assertEqual(self.visitor.get("/talk/board/1").context["post"]["replies"],number)
        self.assertIn("오늘 한림",self.admin.get("/admin/talk/board?q=오늘&category=7&region=한림").text)
        self.assertEqual(self.post(self.admin,"/admin/talk/users",id=1,action="write",until_day="2099-12-31").status_code,303)
        self.assertEqual(self.board().status_code,403)
        self.assertEqual(self.rows("PRAGMA foreign_key_check"),[])

    @patch.dict("os.environ", TALK_PUBLISH_LIMIT="2")
    def test_throttle(self):
        self.board()
        self.board()
        self.assertEqual(self.board().status_code,429)

    def test_photo_reorder_heic_comments_and_sitemap(self):
        import io
        from PIL import Image
        self.execute("INSERT INTO places(name,slug,region,category,category_id,published) VALUES('링크가게','shop','한림','카페',?,1)",(self.category['cafe'],))
        page = "/talk/board/1"
        self.board()
        self.post(self.other,page+"/comment",body="장소를 소개합니다",places=1)
        self.assertIn("링크가게",self.member.get(page).text)
        self.assertEqual(self.board(places=[1,1]).status_code,400)
        self.assertEqual(self.post(self.member,page+"/like",comment=1,liked="1").status_code,303)
        def edit(order):
            stream=io.BytesIO()
            Image.new('RGB',(48,32),'blue').save(stream,format='HEIF')
            return self.member.post(page+"/edit",data=dict(title="사진",body="다섯 장",category_id=7,
                ordered=1,order=order,csrf_token=self.csrf(self.member)),
                files=[("photos",("photo.HEIC",stream.getvalue(),"image/heic"))])
        self.assertEqual(edit(["new"]).status_code,200)
        first=self.rows("SELECT id,file_path FROM talk_photos")[0]
        self.assertEqual(edit(["new",str(first["id"])]).status_code,200)
        self.assertEqual(self.rows("SELECT position FROM talk_photos WHERE id=?",(first["id"],))[0]["position"],1)
        self.assertEqual(self.visitor.get("/uploads/"+first["file_path"]).headers["content-type"],"image/webp")
        self.assertIn(page,self.visitor.get("/sitemap.xml").text)
        self.post(self.admin,"/admin/talk/board",id=1,action="hide")
        self.assertNotIn(page,self.visitor.get("/sitemap.xml").text)
        self.assertEqual(self.visitor.get(page).status_code,404)

    def test_phases_deadline_and_private_paths(self):
        self.network()
        self.execute("UPDATE talk_meetings SET deadline=date('now','+9 hours','+1 day')")
        path="/talk/network/1"
        self.assertEqual(self.visitor.get(path).context["post"]["phase"],"마감 임박")
        self.post(self.other,path+"/apply",message="소개")
        self.execute("UPDATE talk_meetings SET deadline='2001-01-01'")
        self.assertEqual(self.post(self.member,path+"/approve",applicant=2).status_code,409)
        self.assertEqual(self.visitor.get(path).context["post"]["phase"],"모집 완료")
        for route in (path,"/talk/network?phase=모든 모임","/sitemap.xml","/admin/talk/network","/admin/talk/users"):
            res = (self.admin if route.startswith("/admin") else self.visitor).get(route)
            self.assertEqual(res.status_code,200)
            for private in ("승인 전용 집결지","승인 전용 안내","secret123"):
                self.assertNotIn(private,res.text)
        self.execute("UPDATE talk_meetings SET end_date='2001-01-01'")
        self.assertEqual(self.visitor.get(path).context["post"]["phase"],"모임 종료")
        self.execute("UPDATE talk_meetings SET manual='cancelled'")
        self.assertEqual(self.visitor.get(path).context["post"]["phase"],"모집 취소")

    def test_pagination_and_return(self):
        for i in range(18):
            self.execute("INSERT INTO talk_posts(section,user_id,category_id,region,title,body,nonce) "
                         "VALUES('board',1,7,'한림',?,'오름',?)",("여행"+str(i),str(i)))
        self.post(self.admin,"/admin/talk/board",id=1,action="pin")
        data=self.visitor.get("/talk/board?sort=popular&q=오름&region=한림").context
        self.assertEqual(len(data["rows"]),15)
        self.assertEqual(data["rows"][0]["id"],1)
        self.assertEqual(len(self.visitor.get(data["more"]).context["rows"]),3)
        response=self.visitor.get("/talk/board/1",headers={"referer":"http://testserver/talk/board?sort=popular&region=x&secret=hidden"})
        self.assertEqual(response.context["back"],"/talk/board?sort=popular&region=x")
        self.assertEqual(self.visitor.get("/talk/board/1",headers={"referer":"https://elsewhere.invalid/talk/board?q=test"}).context["back"],"/talk/board")

    def test_admin_faq_image_and_non_super(self):
        import io
        from PIL import Image
        path="/admin/talk/faq"
        picture=io.BytesIO()
        Image.new('RGB',(100,50),'green').save(picture,'PNG')
        payload=dict(category_id=2,question="질문",answer="답변",position=2,link="https://www.jeju-know.com/contact")
        res=self.admin.post(path,data=dict(payload,csrf_token=self.csrf(self.admin,"/admin")),
                    files={"photos":("example.png",picture.getvalue(),"image/png")})
        self.assertEqual(res.status_code,200)
        url="/uploads/"+self.rows("SELECT file_path FROM talk_photos")[0]["file_path"]
        self.assertEqual(self.visitor.get(url).status_code,404)
        self.assertEqual(self.admin.get(url).status_code,200)
        self.post(self.admin,path,**payload,id=1,published=1)
        self.assertEqual(self.visitor.get(url).status_code,200)
        self.assertIn(url,self.visitor.get("/talk/faq/1").text)
        self.post(self.admin,path,id=1,action="delete")
        self.assertEqual(self.admin.get(url).status_code,404)
        self.assertFalse((Path(self.database).parent/url.lstrip('/')).exists())
        self.execute("UPDATE users SET role='admin' WHERE id=2")
        self.assertEqual(self.other.get("/admin/talk").status_code,403)
        self.assertEqual(self.post(self.other,path,**payload).status_code,403)

    def test_six_meeting_images_and_edit(self):
        from PIL import Image
        import io
        image=io.BytesIO()
        Image.new('RGB',(32,48),'gold').save(image,'WEBP')
        data=dict(title="정원투어",body="함께해요",category_id=13,region="애월",capacity=3,
                  kind="정기 모임",cost="각자 부담",cycle="매주 토요일",start_date="2099-10-01",
                  start_time="10:00",end_time="11:00",agree="yes",csrf_token=self.csrf(self.member))
        res=self.member.post("/talk/network/write",data=data,
                   files=[("photos",("photo.webp",image.getvalue(),"image/webp"))]*6)
        self.assertEqual(res.status_code,200)
        self.assertEqual(len(res.context["gallery"]["images"]),5)
        self.assertEqual(self.post(self.other,"/talk/network/1/apply",message="첫 여행").status_code,303)
        self.post(self.member,"/talk/network/1/approve",applicant=2)
        self.assertEqual(self.member.post("/talk/network/1/edit",data=dict(data,capacity=2,location="골목길 입구")).status_code,200)
        self.assertIn("골목길 입구",self.other.get("/talk/network/1").text)
        self.assertNotIn("골목길 입구",self.visitor.get("/talk/network/1").text)
        self.assertEqual(self.rows("SELECT phase FROM talk_availability")[0]["phase"],"모집 완료")

    def test_rollback_and_forbidden_link(self):
        import io
        from PIL import Image
        from image_uploads import ImageStore
        data=dict(title="저장 실패",category_id=7,body="등록 전",csrf_token=self.csrf(self.member))
        image=io.BytesIO()
        Image.new("RGB",(16,24),"blue").save(image,"PNG")
        with patch.object(ImageStore,"write",side_effect=OSError("test write failure")):
            result=self.member.post("/talk/board/write",data=data,files={"photos":("test.png",image.getvalue(),"image/png")})
            self.assertEqual(result.status_code,503)
        self.assertEqual(self.rows("SELECT * FROM talk_posts"),[])
        self.assertEqual(self.rows("SELECT * FROM talk_photos"),[])
        self.assertEqual(self.network(chat="http://open.kakao.com/o/Test").status_code,400)
        self.assertEqual(self.rows("SELECT * FROM talk_posts"),[])
        self.assertEqual(self.rows("PRAGMA integrity_check"),[{"integrity_check":"ok"}])
