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


def test_pause_hours_grow_within_day() -> None:
    # 막히면 1시간, 같은 날 또 막히면 2·4시간(11/4 저녁 — 12시간은 지나쳤음)
    from aucs_workers.collectors.polite import pause_hours

    assert [pause_hours(n) for n in (1, 2, 3, 4)] == [2, 4, 4, 4]


def test_step_share_from_env(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # 매시 작업이 단계마다 몫을 나눠 줌 — 앞 단계가 시간 몫을 다 쓰지 않게(11/5)
    monkeypatch.setenv("AUCS_STEP_REQ", "1")
    p = Polite(sleep=lambda s: None, site=None, jitter=False)
    p.call(lambda: {"ok": True}, "1")
    with pytest.raises(DailyLimitReached):
        p.call(lambda: {"ok": True}, "2")


def test_long_block_asks_once_a_day(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # 11/9 오래 막힘: 「until」 전에는 아예 묻지 않고, 지난 뒤 1번 물어 또 막히면 24시간 뒤로
    from datetime import timedelta

    from aucs_workers.collectors import polite as m

    now = m.now_kst

    monkeypatch.setattr(m, "LOGS", tmp_path)
    f = tmp_path / "court_blocked.txt"
    f.write_text(f"x\nuntil {now() + timedelta(hours=3):%Y-%m-%d %H:%M}\n", encoding="utf-8")
    with pytest.raises(Blocked):
        Polite(sleep=lambda s: None)
    f.write_text(f"x\nuntil {now() - timedelta(minutes=1):%Y-%m-%d %H:%M}\n", encoding="utf-8")
    p = Polite(sleep=lambda s: None, jitter=False)  # 확인 차례 — 열림
    with pytest.raises(Blocked):
        p.call(lambda: {"ok": False, "msg": "비정상 IP"}, "확인")
    assert p.count == 1
    nxt = m.read_until(f.read_text(encoding="utf-8"))
    assert nxt is not None and nxt > now() + timedelta(hours=23)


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


def test_hour_max_all_waits_next_hour(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # 11/23: 몫 없이 도는 수집(아침 묶음 · 전국 보관)도 한 시간 861번(11/22 07시)을 넘지 않게 기다림
    import json

    from aucs_workers.collectors import polite as m

    monkeypatch.setattr(m, "LOGS", tmp_path)
    monkeypatch.setattr(m, "REQUEST_GAP_SEC", 0)
    monkeypatch.setattr(m, "HOUR_MAX_ALL", 1)
    slept: list[float] = []

    def sleep(s: float) -> None:
        slept.append(s)
        if s > 60:  # 다음 시간이 된 것처럼
            f = tmp_path / "court_budget.json"
            b = json.loads(f.read_text(encoding="utf-8"))
            b["hours"] = {}
            f.write_text(json.dumps(b), encoding="utf-8")

    p = Polite(sleep=sleep, jitter=False, hourly=False)
    p.call(lambda: {"ok": True}, "1")
    p.call(lambda: {"ok": True}, "2")
    assert any(s > 60 for s in slept)
    b = json.loads((tmp_path / "court_budget.json").read_text(encoding="utf-8"))
    assert sum(b["by"].values()) == 2


def test_history_kept_when_day_changes(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import json

    from aucs_workers.collectors import polite as m

    monkeypatch.setattr(m, "LOGS", tmp_path)
    old = {"date": "2026-11-22", "count": 9, "hours": {"07": 9}, "cap": 8640, "ok_days": 1}
    (tmp_path / "court_budget.json").write_text(json.dumps(old), encoding="utf-8")
    Polite(sleep=lambda s: None, jitter=False)._load()
    lines = (tmp_path / "court_budget_history.jsonl").read_text(encoding="utf-8").splitlines()
    assert json.loads(lines[0])["date"] == "2026-11-22"


def test_minute_share_waits(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """12/13: 모든 수집기 합으로 1분에 20번 — 넘으면 다음 분까지 기다림(깨어난 PC 가 8분에 265번 몰아 막힘)."""
    from aucs_workers.collectors import polite as m

    monkeypatch.setattr(m, "LOGS", tmp_path)
    slept: list[float] = []
    p = m.Polite(sleep=slept.append, jitter=False, hourly=False)
    for _ in range(m.MIN_MAX_ALL):
        p._spend()
    assert not any(s > 30 for s in slept)
    f, b = p._load()
    b["min_k"] = f"{m.now_kst():%H%M}"  # 같은 분에 13번째
    m._save(f, b)
    calls = {"n": 0}

    def fake_sleep(s: float) -> None:
        calls["n"] += 1
        f2, b2 = p._load()
        b2["min_k"] = "x"  # 다음 분이 된 셈
        m._save(f2, b2)

    p._sleep = fake_sleep
    p._spend()
    assert calls["n"] >= 1


def test_block_message_with_status_200_is_block(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """12/13: 법원 막힘 답이 {"status":200, "message":"해당 IP는 … 차단되었습니다."} — ok 로 보면 안 됨."""
    import pytest
    from aucs_workers.collectors import polite as m

    monkeypatch.setattr(m, "LOGS", tmp_path)
    p = m.Polite(sleep=lambda s: None, jitter=False, hourly=False)
    with pytest.raises(m.Blocked):
        p.call(lambda: {"ok": True, "status": 200, "msg": "해당 IP는 비정상적인 접속으로 보안정책에의하여 차단되었습니다."}, "수원 2쪽")
    assert (tmp_path / "court_blocked.txt").exists()


def test_cap_not_above_max() -> None:
    from aucs_workers.collectors import polite as m

    b = m.roll({"date": "2026-12-12", "cap": 19000, "ok_days": 2, "blocked": False}, "2026-12-13", 2500)
    assert b["cap"] == m.CAP_MAX


def test_floor_and_shrink_once_a_day(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """12/14 대표님: 하루 10,000번 아래로 안 내림 · 같은 날 여러 번 막혀도 한 번만 깎음(12/13 6번 깎여 2,948)."""
    from aucs_workers.collectors import polite as m

    monkeypatch.setattr(m, "CAP_MIN", 10000)
    monkeypatch.setattr(m, "LOGS", tmp_path)
    today = m.now_kst().date().isoformat()
    (tmp_path / "court_budget.json").write_text(
        f'{{"date": "{today}", "count": 100, "hours": {{}}, "cap": 15924, "ok_days": 0, "blocked": false}}', encoding="utf-8")
    p = m.Polite(sleep=lambda s: None, jitter=False, hourly=False)
    p._shrink()
    p._shrink()
    p._shrink()
    b = p._load()[1]
    assert b["cap"] == 12739 and b["blocks"] == 3
    assert m.roll({"date": "2026-12-12", "cap": 2948, "ok_days": 0, "blocked": True}, "2026-12-13", 2500)["cap"] == 10000


def test_block_record_and_list_gap(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """12/14 대표님 「막히면 원인을 확실히」: 막힐 때 답 원문 · 직전 1분마다 단계 · 갈래별 수가 한 줄로 남음.
    목록 요청은 모든 수집기 합으로 20초에 한 번까지(12/23, 전엔 5초)."""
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
    rows = [json.loads(x) for x in (tmp_path / m.BLOCK_LOG).read_text(encoding="utf-8").splitlines()]
    assert rows[-1]["why"] == "법원 차단 답" and rows[-1]["what"] == "수원 3쪽" and msg in rows[-1]["msg"]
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


def test_docs_pc_hour_and_minute_cap(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # 12/20: 서류 PC(docs)도 시간당 DOCS_HOUR_MAX 번에서 멈추고, 1분에 DOCS_MIN_MAX 번까지만
    from aucs_workers.collectors import polite as m

    monkeypatch.setattr(m, "LOGS", tmp_path)
    monkeypatch.setenv("AUCS_ROLE", "docs")
    monkeypatch.setattr(m, "DOCS_HOUR_MAX", 25)
    monkeypatch.setattr(m, "DOCS_MIN_MAX", 5)
    slept: list[float] = []
    p = Polite(sleep=lambda s: slept.append(s), jitter=False, hourly=False)
    p.gap = 0
    n = 0
    with pytest.raises(DailyLimitReached):
        for _ in range(100):
            p.call(lambda: {"ok": True}, "시험 문건송달")
            n += 1
    assert n == 25
    assert any(s >= 1 for s in slept)  # 1분 몫을 넘기면 다음 분까지 기다림(간격 0 · 흔들림 없음이라 다른 기다림은 0)


def _fake_clock(monkeypatch, tmp_path, pc: str):  # type: ignore[no-untyped-def]
    # 가짜 시계 · 가짜 응답으로 PC 하나를 2026-12-26 11:00 부터 돌림
    from datetime import datetime, timedelta
    from types import SimpleNamespace

    from aucs_workers.collectors import polite as m

    t = [0.0]
    base = datetime(2026, 12, 26, 11)
    sleep = lambda s: t.__setitem__(0, t[0] + s)  # noqa: E731
    monkeypatch.setattr(m, "LOGS", tmp_path)
    monkeypatch.setenv("AUCS_PC", pc)
    monkeypatch.setenv("AUCS_ROLE", "docs")
    monkeypatch.delenv("AUCS_STEP_REQ", raising=False)
    monkeypatch.delenv("AUCS_DEADLINE", raising=False)
    monkeypatch.setattr(m, "now_kst", lambda: base + timedelta(seconds=t[0]))
    monkeypatch.setattr(m, "time", SimpleNamespace(time=lambda: 1e9 + t[0], monotonic=lambda: t[0], sleep=sleep))
    return Polite(sleep=sleep, jitter=False, hourly=False), t


@pytest.mark.parametrize(("pc", "hour_max", "min_max"), [("2", 250, 6), ("1", 450, 20), ("3", 450, 20)])
def test_pc_hour_and_minute_cap(tmp_path, monkeypatch, pc, hour_max, min_max) -> None:  # type: ignore[no-untyped-def]
    # 12/25: 2번만 시간 250 · 1분 6번, 1 · 3번은 450 · 20번 그대로
    import json

    p, t = _fake_clock(monkeypatch, tmp_path, pc)
    p.gap = 0  # 간격을 빼고 1분 몫만 봄
    for _ in range(min_max):
        p._spend()
    assert t[0] < 60
    p._spend()
    assert t[0] >= 60  # 1분 몫 다음 번은 다음 분까지 기다림
    for _ in range(hour_max - min_max - 1):
        p._spend()
    with pytest.raises(DailyLimitReached):
        p._spend()
    b = json.loads((tmp_path / "court_budget.json").read_text(encoding="utf-8"))
    assert b["hours"] == {"11": hour_max} and max(sum(v.values()) for v in b["mins"].values()) == min_max
    t[0] = 3600
    p._spend()  # 다음 시간에 이어서
