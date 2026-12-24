"""Member-scoped navigation. Never expose another member's application details."""
from contextlib import closing

from fastapi import Request

from admin_ui import page_rows
from .common import uid, STATES, login, need, number, redirect

TABS = dict(posts="내가 작성한 글", comments="내가 작성한 댓글", host="내가 개설한 모임",
            applied="참여 신청한 모임", joined="참여 중인 모임", past="지난 모임", blocks="차단한 사용자")


def activity(c, request, user, tab):
    if tab=="blocks":
        return page_rows(c,request,"b.blocked,u.nickname","FROM talk_blocks b JOIN users u ON u.id=b.blocked",
                         "b.user_id=?",[user],"b.created_at DESC")
    if tab=="comments":
        return page_rows(c,request,"x.id,x.body,p.id pid,p.title,p.section,p.status",
                         "FROM talk_comments x JOIN talk_posts p ON p.id=x.post_id",
                         "x.user_id=? AND x.status!='deleted'",[user],"x.id DESC")
    fields = """p.id pid,p.title,p.section,p.status,m.phase,m.start_date,m.end_date,m.start_time,m.end_time,
                m.cycle,m.undecided,m.capacity,m.seats,m.manual"""
    source = "FROM talk_posts p LEFT JOIN talk_availability m ON m.post_id=p.id"
    args = [user]
    if tab in ("posts","host"):
        where = "p.user_id=? AND p.section=? AND p.status!='deleted'"
        args.append("board" if tab=="posts" else "network")
        if tab=="host":
            fields += """,(SELECT count(*) FROM talk_applications WHERE post_id=p.id AND state='pending') pending"""
    else:
        source += " LEFT JOIN talk_applications a ON a.post_id=p.id AND a.user_id=?"
        fields += ",a.state"
        if tab=="past":
            where = "m.phase IN ('모임 종료','모집 취소') AND (p.user_id=? OR a.state='approved') AND p.status!='deleted'"
            args.append(user)
        else:
            where = "a.state IS NOT NULL"
            if tab=="joined":
                where += " AND a.state='approved' AND m.phase NOT IN ('모임 종료','모집 취소')"
    return page_rows(c,request,fields,source,where,args,"p.id DESC")


def register_account(app, db, render, check, flash):
    @app.get("/account/talk")
    def mine(request: Request):
        user = uid(request)
        if not user:
            return login("/account/talk")
        tab = request.query_params.get("tab","posts")
        need(tab in TABS, status=404)
        with closing(db()) as c:
            items, page = activity(c,request,user,tab)
            return render(request,"account","account",narrow=True,items=items,tab=tab,
                          my_tabs=TABS, page=page, state_names=STATES)

    @app.post("/account/talk/unblock")
    async def unblock(request: Request):
        form=await request.form()
        user=check(request,form)
        with closing(db()) as c,c:
            c.execute("DELETE FROM talk_blocks WHERE user_id=? AND blocked=?", (user,number(form.get("id"))))
        flash(request,"차단을 해제했습니다.")
        return redirect("/account/talk?tab=blocks")


def withdraw_account(c, user):
    # Keep the same anonymised authorship as existing member contributions.
    c.execute("DELETE FROM talk_drafts WHERE user_id=?", (user,))
    c.execute("""UPDATE talk_applications SET state='withdrawn',message='',updated_at=CURRENT_TIMESTAMP
                 WHERE user_id=? AND state IN ('pending','approved')""",(user,))
    c.execute("""UPDATE talk_meetings SET manual='cancelled' WHERE post_id IN
                 (SELECT p.id FROM talk_posts p JOIN talk_availability m ON p.id=m.post_id
                  WHERE p.user_id=? AND m.phase NOT IN ('모임 종료','모집 취소'))""",(user,))
