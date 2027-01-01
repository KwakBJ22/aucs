import pytest
from aucs_workers.collectors.polite import Blocked, DailyLimitReached, Polite


@pytest.fixture(autouse=True)
def _old_floor(monkeypatch):  # type: ignore[no-untyped-def]
    """옛 시험은 작은 한도로 늘고 줄기를 봄 — 하한(12/14 10,000)은 아래 따로 시험."""
    from aucs_workers.collectors import polite as m

    monkeypatch.setattr(m, "CAP_MIN", 800)


def test_stops_after_three_bad_answers() -> None:
    calls = []
    p = Polite(sleep=lambda s: None, site=None, jitter=False)
    with pytest.raises(Blocked):
        p.call(lambda: calls.append(1) or {"ok": False, "status": 403}, "시험")
    assert len(calls) == 3


def test_daily_limit() -> None:
    p = Polite(daily_limit=1, sleep=lambda s: None, site=None, jitter=False)
    p.call(lambda: {"ok": True}, "1")
    with pytest.raises(DailyLimitReached):
        p.call(lambda: {"ok": True}, "2")


def test_block_marker_stops_next_run(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # 막히면 표시를 남기고, 다음 수집기는 켜자마자 멈춤(11/4 법원 「비정상 IP」)
    from aucs_workers.collectors import polite as m

    monkeypatch.setattr(m, "LOGS", tmp_path)
    p = Polite(sleep=lambda s: None, jitter=False)
    with pytest.raises(Blocked):
        p.call(lambda: {"ok": False, "msg": "비정상 IP 입니다"}, "시험")
    assert p.count == 1  # 「비정상」은 다시 시도하지 않음
    with pytest.raises(Blocked):
        Polite(sleep=lambda s: None)


def test_site_budget_shared(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from aucs_workers.collectors import polite as m

    monkeypatch.setattr(m, "LOGS", tmp_path)
    monkeypatch.setitem(m.SITE_DAY_MAX, "court", 2)
    a = Polite(sleep=lambda s: None, jitter=False, hourly=False)
    b = Polite(sleep=lambda s: None, jitter=False, hourly=False)
    a.call(lambda: {"ok": True}, "1")
    b.call(lambda: {"ok": True}, "2")
    with pytest.raises(DailyLimitReached):
        a.call(lambda: {"ok": True}, "3")


def test_budget_grows_after_quiet_days_and_shrinks_on_block() -> None:
    # 2,500번은 시작점 — 3일 무사하면 20% 올리고(11/18, 처음엔 7일), 막히면 40% 내림
    from aucs_workers.collectors.polite import hour_share, roll

    b: dict = {}
    for d in range(1, 5):
        b = roll(b, f"2026-11-{d:02d}", 2500)
    assert b["cap"] == 3000 and b["ok_days"] == 0
    b["blocked"] = True
    assert roll(b, "2026-11-09", 2500)["ok_days"] == 0
    assert hour_share(2500) == 139


def test_budget_ignores_older_clock() -> None:
    # 11/18: 시계가 하루 늦은 곳이 읽어도 셈 · 한도 · 무사한 날을 건드리지 않음(날짜가 엇갈려 20,000 까지 오른 사고)
    from aucs_workers.collectors.polite import roll

    b = {"date": "2026-11-18", "count": 140, "hours": {"06": 140}, "cap": 3000, "ok_days": 6}
    for _ in range(10):
        b = roll(b, "2026-11-17", 2500)
        b = roll(b, "2026-11-18", 2500)
    assert (
        b["date"] == "2026-11-18" and b["count"] == 140 and b["cap"] == 3000 and b["ok_days"] == 6
    )
    nxt = roll(b, "2026-11-19", 2500)
    assert nxt["cap"] == 3600 and nxt["count"] == 0


def test_hour_share_stops_hourly_job(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from aucs_workers.collectors import polite as m

    monkeypatch.setattr(m, "LOGS", tmp_path)
    monkeypatch.setattr(m, "REQUEST_GAP_SEC", 0)
    monkeypatch.setitem(m.SITE_DAY_MAX, "court", 18)  # 시간 몫 1번
    p = Polite(sleep=lambda s: None, jitter=False)
    p.call(lambda: {"ok": True}, "1")
    with pytest.raises(DailyLimitReached):
        p.call(lambda: {"ok": True}, "2")
    Polite(sleep=lambda s: None, jitter=False, hourly=False).call(lambda: {"ok": True}, "목록")


def test_step_share_from_env(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # 매시 작업이 단계마다 몫을 나눠 줌 — 앞 단계가 시간 몫을 다 쓰지 않게(11/5)
    monkeypatch.setenv("AUCS_STEP_REQ", "1")
    p = Polite(sleep=lambda s: None, site=None, jitter=False)
    p.call(lambda: {"ok": True}, "1")
    with pytest.raises(DailyLimitReached):
        p.call(lambda: {"ok": True}, "2")


def test_until_line_stops(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # 11/9 오래 막힘: 손으로 적은 「until」 전에는 아예 묻지 않음
    from datetime import timedelta

    from aucs_workers.collectors import polite as m

    monkeypatch.setattr(m, "LOGS", tmp_path)
    (tmp_path / "court_blocked.txt").write_text(
        f"x\nuntil {m.now_kst() + timedelta(hours=3):%Y-%m-%d %H:%M}\n", encoding="utf-8"
    )
    with pytest.raises(Blocked):
        Polite(sleep=lambda s: None)


def test_hour_key_is_korea_time(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # 11/21: 관리자 요청으로 돈 수집이 장부에 세계 표준시 시각(03시)으로 적혔음 → 늘 한국 시각
    import json
    from datetime import datetime, timedelta, timezone

    from aucs_workers.collectors import polite as m

    monkeypatch.setattr(m, "LOGS", tmp_path)
    monkeypatch.setattr(m, "REQUEST_GAP_SEC", 0)
    Polite(sleep=lambda s: None, jitter=False, hourly=False).call(lambda: {"ok": True}, "1")
    b = json.loads((tmp_path / "court_budget.json").read_text(encoding="utf-8"))
    k = datetime.now(timezone(timedelta(hours=9)))
    assert b["date"] == k.date().isoformat() and list(b["hours"]) == [f"{k:%H}"]


def test_history_kept_when_day_changes(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import json

    from aucs_workers.collectors import polite as m

    monkeypatch.setattr(m, "LOGS", tmp_path)
    old = {"date": "2026-11-22", "count": 9, "hours": {"07": 9}, "cap": 8640, "ok_days": 1}
    (tmp_path / "court_budget.json").write_text(json.dumps(old), encoding="utf-8")
    Polite(sleep=lambda s: None, jitter=False)._load()
    lines = (tmp_path / "court_budget_history.jsonl").read_text(encoding="utf-8").splitlines()
    assert json.loads(lines[0])["date"] == "2026-11-22"


def test_block_message_with_status_200_is_block(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """12/13: 법원 막힘 답이 {"status":200, "message":"해당 IP는 … 차단되었습니다."} — ok 로 보면 안 됨."""
    import pytest
    from aucs_workers.collectors import polite as m

    monkeypatch.setattr(m, "LOGS", tmp_path)
    p = m.Polite(sleep=lambda s: None, jitter=False, hourly=False)
    with pytest.raises(m.Blocked):
        p.call(
            lambda: {
                "ok": True,
                "status": 200,
                "msg": "해당 IP는 비정상적인 접속으로 보안정책에의하여 차단되었습니다.",
            },
            "수원 2쪽",
        )
    assert (tmp_path / "court_blocked.txt").exists()


def test_cap_not_above_max() -> None:
    from aucs_workers.collectors import polite as m

    b = m.roll(
        {"date": "2026-12-12", "cap": 19000, "ok_days": 2, "blocked": False}, "2026-12-13", 2500
    )
    assert b["cap"] == m.CAP_MAX


def test_floor_and_shrink_once_a_day(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """12/14 대표님: 하루 10,000번 아래로 안 내림 · 같은 날 여러 번 막혀도 한 번만 깎음(12/13 6번 깎여 2,948)."""
    from aucs_workers.collectors import polite as m

    monkeypatch.setattr(m, "CAP_MIN", 10000)
    monkeypatch.setattr(m, "LOGS", tmp_path)
    today = m.now_kst().date().isoformat()
    (tmp_path / "court_budget.json").write_text(
        f'{{"date": "{today}", "count": 100, "hours": {{}}, "cap": 15924, "ok_days": 0, "blocked": false}}',
        encoding="utf-8",
    )
    p = m.Polite(sleep=lambda s: None, jitter=False, hourly=False)
    p._shrink()
    p._shrink()
    p._shrink()
    b = p._load()[1]
    assert b["cap"] == 12739 and b["blocks"] == 3
    assert (
        m.roll(
            {"date": "2026-12-12", "cap": 2948, "ok_days": 0, "blocked": True}, "2026-12-13", 2500
        )["cap"]
        == 10000
    )


def test_block_record_and_list_gap(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """12/14 대표님 「막히면 원인을 확실히」: 막힐 때 답 원문 · 직전 1분마다 단계 · 갈래별 수가 한 줄로 남음.
    목록도 주소 단계 간격(단계 3 = 20초, 12/27)."""
    import json

    from aucs_workers.collectors import polite as m

    monkeypatch.setattr(m, "LOGS", tmp_path)
    slept: list[float] = []
    p = m.Polite(sleep=slept.append, jitter=False, hourly=False)
    p.call(lambda: {"ok": True}, "수원 1쪽")
    p.call(lambda: {"ok": True}, "수원 2쪽")
    assert any(s >= 19.0 for s in slept)  # 두 번째 목록은 20초 간격을 기다림
    p.call(lambda: {"ok": True}, "2026타경1 물건상세1")
    b = p._load()[1]
    assert b["kinds"] == {"목록": 2, "물건상세": 1}
    assert sum(sum(v.values()) for v in b["mins"].values()) == 3
    msg = "해당 IP는 비정상적인 접속으로 보안정책에의하여 차단되었습니다."
    with pytest.raises(m.Blocked):
        p.call(lambda: {"ok": True, "status": 200, "msg": msg}, "수원 3쪽")
    rows = [
        json.loads(x) for x in (tmp_path / m.BLOCK_LOG).read_text(encoding="utf-8").splitlines()
    ]
    assert (
        rows[-1]["why"] == "법원 차단 답"
        and rows[-1]["what"] == "수원 3쪽"
        and msg in rows[-1]["msg"]
    )
    assert rows[-1]["kind"] == "목록" and sum(rows[-1]["per_min"].values()) == 4


def test_other_collector_block_stops_running_one(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """12/14: 다른 수집기가 막힌 뒤에는 이미 돌던 수집기도 더 묻지 않음(12/13 막힌 뒤 몇 시간 두드림)."""
    import os
    import time as t

    from aucs_workers.collectors import polite as m

    monkeypatch.setattr(m, "LOGS", tmp_path)
    p = m.Polite(sleep=lambda s: None, jitter=False, hourly=False)
    p.call(lambda: {"ok": True}, "1")
    bf = tmp_path / "court_blocked.txt"
    bf.write_text("x", encoding="utf-8")
    os.utime(bf, (t.time() + 5, t.time() + 5))
    with pytest.raises(m.Blocked):
        p.call(lambda: {"ok": True}, "2")


def test_req_kind() -> None:
    from aucs_workers.collectors.polite import req_kind

    assert req_kind("서산지원 1쪽") == "목록"
    assert req_kind("2026타경50147 물건상세1") == "물건상세"
    assert req_kind("2026타경50147 현황조사") == "서류"
