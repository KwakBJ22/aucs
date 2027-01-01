"""12/22: 남는 시간 채우기 없앰 — 할 일 0건이면 차례 끝 · 보관은 하루 한 번 300번까지 · 막힌 날 안 함."""

import json
from datetime import datetime
from typing import Any

import pytest
from aucs_workers.collectors.polite import EXTRA_DAY_MAX
from aucs_workers.jobs import court_hourly as ch


@pytest.fixture
def turn(monkeypatch, tmp_path):  # type: ignore[no-untyped-def]
    """docs_main 한 차례를 가짜 하위 작업으로 돌림. calls = 불린 (모듈, 플래그, STEP_REQ), cost = 플래그별 쓰는 요청 수."""
    st: dict[str, Any] = {"count": 0, "calls": [], "cost": {}, "blocked": False}
    monkeypatch.setattr(ch, "EXTRA_LEDGER", tmp_path / "extra.json")
    monkeypatch.setattr(ch, "extra_blocked", lambda: st["blocked"])
    monkeypatch.setattr(ch, "court_count", lambda: st["count"])
    for name in ("heartbeat", "morning_items", "kapa_watch", "finish_kapa"):
        monkeypatch.setattr(ch, name, lambda *a, **k: None)
    monkeypatch.setattr(ch, "nationwide_due", lambda now: False)
    monkeypatch.setattr(ch, "start_kapa", lambda: (None, datetime.now()))

    def fake_call(cmd, env, until):  # type: ignore[no-untyped-def]
        flag = cmd[-1] if cmd[-1].startswith("--") else cmd[2].rsplit(".", 1)[-1]
        if flag.isdigit():  # --slice 5
            flag = "--slice"
        st["calls"].append((flag, env.get("AUCS_STEP_REQ")))
        st["count"] += min(st["cost"].get(flag, 0), int(env.get("AUCS_STEP_REQ") or 10**9))
        return 0

    monkeypatch.setattr(ch, "_call", fake_call)
    return st


EXTRAS = {"--archive", "--old", "--slice"}


def flags(st: dict[str, Any]) -> list[str]:
    return [c[0] for c in st["calls"]]


def test_zero_work_turn_ends_without_extras_when_already_opened_today(turn) -> None:  # type: ignore[no-untyped-def]
    ch.EXTRA_LEDGER.write_text(
        json.dumps({"date": datetime.now().date().isoformat(), "used": 0, "opened": True})
    )
    ch.docs_main()
    assert not EXTRAS & set(flags(turn))
    assert set(flags(turn)) >= {"--soon", "--gaps", "--new", "--details"}  # 급한 순서는 그대로


def test_extras_once_a_day_and_capped(turn) -> None:  # type: ignore[no-untyped-def]
    turn["cost"] = {"--archive": 5000, "--old": 5000, "--slice": 5000}
    ch.docs_main()
    assert EXTRAS & set(
        flags(turn)
    )  # 첫 차례에 열림(전국 목록이 몫을 다 쓰면 나머지는 0이라 안 불림)
    assert all(int(r) <= EXTRA_DAY_MAX for f, r in turn["calls"] if f in EXTRAS)
    assert turn["count"] <= EXTRA_DAY_MAX  # 셋을 합쳐도 하루 300번 안
    n = len(turn["calls"])
    ch.docs_main()  # 같은 날 다음 차례
    assert not EXTRAS & set(flags(turn)[n:])


def test_no_extras_on_blocked_day(turn) -> None:  # type: ignore[no-untyped-def]
    turn["blocked"] = True
    ch.docs_main()
    assert not EXTRAS & set(flags(turn))
    assert not ch.extras_open()


def test_onbid_retries_server_timeout(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # 12/29: 504 「서비스 연결실패(05)」 한 번에 공매 전부 실패
    import httpx
    from aucs_workers.collectors import onbid

    monkeypatch.setattr(onbid.time, "sleep", lambda s: None)
    answers = [httpx.Response(504, text='{"returnReasonCode":"05"}'),
               httpx.Response(200, json={"resultCode": "00", "totalCount": 1, "item": [{"a": 1}]})]  # fmt: skip
    client = httpx.Client(transport=httpx.MockTransport(lambda req: answers.pop(0)))
    assert onbid.call(client, "k", "p", {}) == ([{"a": 1}], 1)
