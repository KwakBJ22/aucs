"""사용 기록(할 일 5, 10/27): 화면 이동·주요 동작만. 성공 지표(처음 판단까지 시간·관심 등록률·주간 재방문)용.

웹은 navigator.sendBeacon 으로 text/plain 을 보냄(사전 확인 없이 한 번에). 이름·이메일은 받지 않음.
토큰이 같이 오면 확인해서 user_id 로 남기고, 틀리면 익명으로.
"""

import json
import re

from fastapi import APIRouter, HTTPException, Request, Response

from aucs_api.auth.user import current_user_id
from aucs_api.db import connect

router = APIRouter()
# auth_lost · auth_boot(11/29): 브라우저가 로그인을 잃은 순간 — item_id 칸에 까닭(사건:화면:칸 남음) 짧게
KINDS = {"view", "start_done", "item_view", "watch_add", "calc", "bid_sheet", "login", "logout", "alert_on",
         "auth_lost", "auth_boot"}  # fmt: skip
# 12/20: 로그인은 실제 로그인(auth.users.last_sign_in_at) 한 번에 한 줄 — 화면이 SIGNED_IN 을 여러 번 보내도(다시 열기 · 창 돌아오기) 한 번만
LOGIN_SQL = """insert into app.events (anon_id, user_id, kind, path, item_id)
select %s, %s, 'login', %s, %s
where not exists (select 1 from app.events e join auth.users u on u.id = e.user_id
                  where e.user_id = %s and e.kind = 'login' and e.at >= u.last_sign_in_at - interval '1 minute')"""
_ANON = re.compile(r"^[A-Za-z0-9-]{8,40}$")


@router.post("/events", status_code=204)
async def post_event(request: Request) -> Response:
    raw = await request.body()
    if len(raw) > 4000:
        return Response(status_code=204)
    try:
        d = json.loads(raw or b"{}")
    except ValueError:
        return Response(status_code=204)
    kind, anon = str(d.get("k") or ""), str(d.get("a") or "")
    if kind not in KINDS or not _ANON.match(anon):
        return Response(status_code=204)
    uid = None
    if tok := d.get("t"):
        try:
            uid = current_user_id(f"Bearer {tok}")
        except HTTPException:
            uid = None
    path = str(d.get("p") or "")[:200] or None
    item = str(d.get("i") or "")[:80] or None
    if (
        kind in ("login", "logout") and not uid
    ):  # 누구인지 모르는 로그인 · 로그아웃은 회원 기록에 못 붙임
        return Response(status_code=204)
    with connect() as c:
        if kind == "login":
            c.execute(LOGIN_SQL, (anon, uid, path, item, uid))
        else:
            c.execute(
                "insert into app.events (anon_id, user_id, kind, path, item_id) values (%s, %s, %s, %s, %s)",
                (anon, uid, kind, path, item),
            )
    return Response(status_code=204)
