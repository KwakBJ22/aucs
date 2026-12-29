"""수집 상태 올리기(12/28) — 상태 한 마디 · 받은 수 · DB 에 못 붙어도 수집은 계속."""

from datetime import date, timedelta

from aucs_workers import pc_status
from aucs_workers.collectors import kapa_pdf, kapa_queue


def test_state_of() -> None:
    s = pc_status.state_of
    base = dict(off=False, blocked=False, three=0, sum_max=400, count=0, cap=100, window=True)
    assert s(**base) == "받는 중"
    assert s(**{**base, "window": False}) == "창 없음"
    assert s(**{**base, "count": 100}) == "쉼: 한도"
    assert s(**{**base, "count": 100, "three": 400}) == "쉼: 3일 400"
    assert s(**{**base, "three": 400, "blocked": True}) == "쉼: 막힘"
    assert s(**{**base, "blocked": True, "off": True}) == "꺼짐"


def test_snapshot_counts_real_receipts_not_filled_ledger(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # 12/28 1번: 최근 3일 합이 차면 장부 count 를 한도까지 채움 — 「받은 수」는 받음 기록에서
    today = date.today()
    log = tmp_path / "kapa_assist.log"
    log.write_text(
        "".join(f"{today:%m-%d} 07:1{i} k 받음 · 누적\n" for i in range(3)), encoding="utf-8"
    )
    monkeypatch.setattr(kapa_pdf, "ASSIST_LOG", log)
    monkeypatch.setattr(kapa_pdf, "BLOCKED", tmp_path / "no_blocked")
    monkeypatch.setattr(kapa_pdf, "COURT_BLOCKED", tmp_path / "no_court")
    monkeypatch.setattr(kapa_queue, "current_ssid", lambda: "AndroidHotspot0098")
    monkeypatch.delenv("AUCS_KAPA_END", raising=False)
    hist = {
        (today - timedelta(days=1)).isoformat(): 200,
        (today - timedelta(days=2)).isoformat(): 199,
    }
    got = pc_status.snapshot(budget={"count": 100, "cap": 100, "hist": hist})
    assert (got["kapa_today"], got["kapa_3day"], got["kapa_state"]) == (3, 402, "쉼: 3일 400")
    assert got["is_hotspot"] is True and got["queue_n"] == 0


def test_report_never_stops_collection_and_never_reaches_db(monkeypatch, capsys) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(pc_status, "snapshot", lambda *a: {"kapa_today": 0})
    monkeypatch.setattr(pc_status, "_failed", False)
    pc_status.report()  # conftest: DATABASE_URL 이 빈 값 → connect 가 막힘
    pc_status.report()
    assert capsys.readouterr().out.count("[PC 상태] 못 올림") == 1


def test_rest_keeps_real_count_and_next_day_sum(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # 12/29: 쉬는 날 count 를 한도로 채워 3일 합이 부풀었음
    from datetime import datetime

    from aucs_workers.jobs import court_hourly

    monkeypatch.setattr(kapa_pdf, "BUDGET", tmp_path / "kapa_budget.json")
    monkeypatch.setattr(
        kapa_pdf, "ASSIST_LOG", tmp_path / "none.log"
    )  # 장부에 지난 날이 없으면 받음 기록을 읽음
    monkeypatch.setattr(court_hourly, "LOCK", tmp_path / "court_hourly.lock")
    today = datetime.now().date()
    for reason in ("3일 400", "한도", "막힘"):
        b = {"date": today.isoformat(), "count": 37, "cap": 150, "hist": {}}
        kapa_pdf.rest_today(b, reason)
        assert court_hourly.kapa_resting()
        nxt = kapa_pdf.load_budget(today + timedelta(days=1))
        assert nxt["hist"][today.isoformat()] == 37 and nxt["count"] == 0
        assert "rest_reason" not in nxt
        assert kapa_pdf.week_left(nxt, today + timedelta(days=1)) == kapa_pdf.SUM_MAX - 37


def test_ledger_is_never_filled_up_to_cap() -> None:
    import inspect

    src = inspect.getsource(kapa_pdf.main)
    assert 'max(int(budget["count"]), int(budget["cap"]))' not in src
    assert src.count('budget["count"] = int(budget["count"]) + 1') == 1
