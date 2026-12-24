"""Meeting rules. Call writes only within BEGIN IMMEDIATE, including the capacity check."""
from issue_discovery import public_where
from issue_times import TIME_OPTIONS
from .common import (KINDS, COSTS, PHASES, STATES, blocked, day, insert, link, need, number,
                     owner, text, today, update)

ACTIONS = {"apply", "withdraw", "approve", "reject", "revoke", "close", "reopen", "cancel"}


def event(c, key):
    if not key:
        return None
    where, params = public_where()
    row = c.execute(f"""SELECT id,slug,title,event_start,event_end,start_time,end_time,region,venue,address
                        FROM news_posts WHERE id=? AND {where}""", [number(key), *params]).fetchone()
    return dict(row) if row else None


def defaults(item):
    if not item:
        return {}
    same = item["event_start"] == item["event_end"]
    return dict(title=item["title"][:60], region=item["region"], venue=item["venue"] or item["address"] or "",
                start_date=item["event_start"] if same else "", end_date=item["event_end"] if same else "",
                start_time=item["start_time"] if item["start_time"] in TIME_OPTIONS else "",
                end_time=item["end_time"] if item["end_time"] in TIME_OPTIONS else "")


def private(c, post_id, user):
    # Fetch the protected fields only after both identity and current participation match.
    return c.execute("""SELECT d.location,d.instructions,d.chat FROM talk_private d
        JOIN talk_posts p ON p.id=d.post_id
        WHERE p.id=? AND p.status='visible' AND (p.user_id=? OR EXISTS(
        SELECT 1 FROM talk_applications a WHERE a.user_id=? AND a.post_id=p.id AND a.state='approved'))""",
        (post_id, user, user)).fetchone()


def save_meeting(c, post_id, form, editing):
    prior = c.execute("SELECT * FROM talk_availability WHERE post_id=?", (post_id,)).fetchone()
    if editing:
        need(prior["phase"] not in ("모임 종료","모집 취소"), "종료·취소된 모임은 수정할 수 없습니다.")
    kind, cost = form.get("kind"), form.get("cost")
    need(kind in KINDS, "모임 형태를 선택해주세요.", "kind")
    need(cost in COSTS, "비용을 선택해주세요.", "cost")
    need(form.get("region"), "지역을 선택해주세요.", "region")
    need(form.get("agree")=="yes", "모임 운영수칙에 동의해주세요.", "agree")
    capacity = number(form.get("capacity"), "capacity", 2, 9999)
    need(not prior or capacity >= prior["seats"], "승인 인원보다 정원을 줄일 수 없습니다.", "capacity")
    amount = number(form.get("amount"), "amount", 1, 999999999) if cost=="참가비 있음" else 0
    deadline = day(form, "deadline")
    start, end = day(form, "start_date"), day(form, "end_date")
    st, et = text(form, "start_time", 5), text(form, "end_time", 5)
    undecided = bool(form.get("undecided"))
    event_id = prior["event_id"] if prior else number(form["event"]) if form.get("event") else None
    original = event(c, event_id)
    need(not event_id or editing or original, "공개된 EVENT가 아닙니다.")
    if undecided:
        need(not original, "실제 참여 날짜를 선택해주세요.", "undecided")
        start = st = et = ""
        if kind=="일회성 모임":
            end = ""
    else:
        need(start, "시작일을 선택해주세요.", "start_date")
        if kind=="일회성 모임":
            end = end or start
        need(not st or st in TIME_OPTIONS, "시작 시간을 확인해주세요.", "start_time")
        need(not et or (et in TIME_OPTIONS and st), "시작 시간과 종료 시간을 확인해주세요.", "end_time")
        need(not et or ((kind=="일회성 모임" and end>start) or et>st),
             "종료 시각이 시작 시각보다 늦어야 합니다.", "end_time")
    if original:
        need(original["event_start"] <= start <= original["event_end"] and
             (not end or end<=original["event_end"]), "행사 기간 안에서 참여 날짜를 선택해주세요.", "start_date")
        end = end or original["event_end"]
    need(not end or (end>=start and end>=today()), "종료일을 확인해주세요.", "end_date")
    need(not deadline or ((not end or deadline<=end) and
         (deadline>=today() or (prior and prior["deadline"]==deadline))), "마감일을 확인해주세요.", "deadline")
    values = dict(event_id=event_id, kind=kind, cost=cost, capacity=capacity, amount=amount,
                  cycle=text(form, "cycle", 80, True) if kind=="정기 모임" else "",
                  start_date=start, end_date=end, start_time=st, end_time=et, undecided=int(undecided),
                  venue=text(form, "venue", 160), deadline=deadline,
                  **{k:text(form,k,500) for k in ("conditions","supplies","caution")})
    hidden = dict(location=text(form, "location", 300), instructions=text(form, "instructions", 1000),
                  chat=link(form, "chat", chat=True))
    for table, data in (("talk_meetings",values),("talk_private",hidden)):
        if editing:
            update(c, table, data, "post_id", post_id)
        else:
            insert(c, table, dict(post_id=post_id, **data))
    need(c.execute("SELECT phase FROM talk_availability WHERE post_id=?", (post_id,)).fetchone()[0]!="모임 종료",
         "이미 종료된 일정입니다.", "end_date")


def context(c, post, user):
    pid = post["id"]
    host = user == post["user_id"]
    application = c.execute("SELECT state,message FROM talk_applications WHERE post_id=? AND user_id=?",
                            (pid,user)).fetchone()
    state = application["state"] if application else ""
    guests = []
    if host:
        guests = c.execute("""SELECT a.user_id,a.message,a.state,u.nickname FROM talk_applications a
            JOIN users u ON u.id=a.user_id WHERE a.post_id=? AND a.state IN ('pending','approved')
            ORDER BY a.state DESC,a.created_at""", (pid,)).fetchall()
    details = private(c,pid,user) if host or state=="approved" else None
    return dict(event=event(c, post["event_id"]), guests=guests, application=application, state=state,
                state_names=STATES, private=details, recruiting=post["phase"] in PHASES[:2])


def act(c, post, user, form, action):
    pid = post["id"]
    recruiting = post["phase"] in PHASES[:2]
    if action=="apply":
        need(user!=post["user_id"], "개설자는 이미 참여 중입니다.", status=403)
        need(recruiting, "모집이 마감되었어요.", status=409)
        msg = text(form, "message", 500, True)
        result = c.execute("""INSERT INTO talk_applications(post_id,user_id,state,message) VALUES(?,?,'pending',?)
                ON CONFLICT(post_id,user_id) DO UPDATE SET state='pending',message=excluded.message,
                updated_at=CURRENT_TIMESTAMP WHERE state='withdrawn'""", (pid,user,msg))
        need(result.rowcount, "이미 신청한 모임입니다.", status=409)
        return "참여 신청이 완료되었습니다."
    if action=="withdraw":
        result = c.execute("""UPDATE talk_applications SET state='withdrawn',updated_at=CURRENT_TIMESTAMP
            WHERE post_id=? AND user_id=? AND state IN ('approved','pending')""", (pid,user))
        need(result.rowcount, "취소 가능한 신청이 없습니다.", status=409)
        return "참여를 취소했습니다."
    owner(post,user)
    if action in ("close","reopen","cancel"):
        need(post["phase"] not in PHASES[3:], "종료되었거나 취소된 모임입니다.", status=409)
        need(post["manual"]!="stopped" or action=="cancel", "관리자가 모집을 중단했습니다.", status=403)
        manual = {"close":"closed","reopen":"open","cancel":"cancelled"}[action]
        c.execute("UPDATE talk_meetings SET manual=? WHERE post_id=?", (manual,pid))
        return "모집 상태를 변경했습니다."
    applicant = number(form.get("applicant"))
    if action=="approve":
        need(recruiting and post["seats"]<post["capacity"], "모집이 마감되었어요.", status=409)
        need(not blocked(c, user, applicant) and c.execute("""SELECT 1 FROM users WHERE id=? AND status='active'
            AND NOT EXISTS (SELECT 1 FROM talk_restrictions WHERE user_id=? AND mode='ban'
            AND (until_day='' OR until_day>=?))""", (applicant,applicant,today())).fetchone(),
            "현재 승인할 수 없는 회원입니다.", status=403)
    before, after = {"approve":("pending","approved"),"reject":("pending","rejected"),
                     "revoke":("approved","revoked")}[action]
    result = c.execute("""UPDATE talk_applications SET state=?,updated_at=CURRENT_TIMESTAMP
        WHERE post_id=? AND user_id=? AND state=?""", (after,pid,applicant,before))
    need(result.rowcount, "신청 상태가 변경되었습니다.", status=409)
    return STATES[after] + " 처리했습니다."
