import os
import time

from aucs_workers.jobs import court_hourly as m


def test_dead_lock_does_not_block(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # 11/22: 09:10 차례가 끊긴 뒤 남은 잠금 때문에 10:10 차례가 건너뜀
    lock = tmp_path / "court_hourly.lock"
    monkeypatch.setattr(m, "LOCK", lock)
    assert not m.busy()
    lock.write_text(str(os.getpid()), encoding="utf-8")
    assert m.busy()  # 살아 있는 프로세스 → 기다림
    monkeypatch.setattr(m, "alive", lambda pid: False)
    assert not m.busy()  # 이미 끝난 프로세스 → 바로 돎
    monkeypatch.setattr(m, "alive", lambda pid: True)
    old = time.time() - 71 * 60
    os.utime(lock, (old, old))
    assert not m.busy()  # 70분 지나면 예전처럼 돎


def test_alive() -> None:
    assert m.alive(os.getpid()) and not m.alive(0)


def test_nationwide_once_a_day_from_14(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from datetime import datetime

    monkeypatch.setattr(m, "NATIONWIDE_DONE", tmp_path / "done")
    assert not m.nationwide_due(datetime(2026, 11, 23, 14, 10))  # 11/26 밤부터 멈춤
    monkeypatch.setattr(m, "NATIONWIDE_ON", True)
    assert not m.nationwide_due(datetime(2026, 11, 23, 13, 10))
    assert m.nationwide_due(datetime(2026, 11, 23, 14, 10))
    (tmp_path / "done").write_text("2026-11-23", encoding="utf-8")
    assert not m.nationwide_due(datetime(2026, 11, 23, 16, 10))
    assert m.nationwide_due(datetime(2026, 11, 24, 14, 10))


def test_official_prices_once_a_day_from_15(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from datetime import datetime

    monkeypatch.setattr(m, "OFFICIAL_DONE", tmp_path / "done")
    assert not m.official_due(datetime(2026, 11, 25, 14, 10))
    assert m.official_due(datetime(2026, 11, 25, 16, 10))
    (tmp_path / "done").write_text("2026-11-25", encoding="utf-8")
    assert not m.official_due(datetime(2026, 11, 25, 17, 10))


def test_docs_pc_runs_only_archive(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # 11/26: 2번 PC(AUCS_ROLE=docs)는 서류 보관만, 1번 PC 는 2번 PC 가 살아 있으면 서류 보관을 건너뜀
    calls: list[list[str]] = []
    monkeypatch.setattr(m, "LOCK", tmp_path / "lock")
    monkeypatch.setattr(m, "NATIONWIDE_DONE", tmp_path / "nw")
    monkeypatch.setattr(m, "OFFICIAL_DONE", tmp_path / "of")
    # 남는 시간 일 장부도 임시로 — 진짜 장부를 읽고 쓰면 그날 결과가 갈리고, 이 PC 의 그날 몫이 「이미 열었음」이 됨(1/1)
    monkeypatch.setattr(m, "EXTRA_LEDGER", tmp_path / "extra.json")
    monkeypatch.setattr(m, "extra_blocked", lambda: False)
    monkeypatch.setattr(m, "SERVICE", range(0, 24))
    monkeypatch.setattr(m, "heartbeat", lambda *a, **k: None)
    monkeypatch.setattr(m, "morning_items", lambda: None)
    monkeypatch.setattr(m, "nationwide_due", lambda now: False)
    monkeypatch.setattr(m, "official_due", lambda now: False)
    monkeypatch.setattr(m, "_cap", lambda: 1800)
    monkeypatch.setattr(m.subprocess, "call", lambda cmd, **kw: calls.append(cmd) or 0)
    # 11/29: 1번 PC 는 감정평가서 원본(kapa_pdf)을 뒤에서 띄움 — 시험에서는 띄우지 않고 기록만
    monkeypatch.setattr(
        m.subprocess,
        "Popen",
        lambda cmd, **kw: (
            calls.append(cmd) or type("P", (), {"wait": lambda self, timeout=None: 0})()
        ),
    )
    monkeypatch.setenv("AUCS_ROLE", "docs")
    m.main()
    # 11/26 밤: 2번 PC 는 명세서 원본 → 서류 보관
    # 11/29 대표님: 감정평가서 원본을 뒤에서(--hourly) · 지난 60일 명세서(--old)는 미룸
    # 12/15: 감정평가서는 --assist 창(7:10 전에는 띄우지 않음) — 시각에 따라 달라 순서만 봄
    # 12/29~30: 급한 명세서(--soon) · 빈 곳(--gaps) · 새 사건(--new) · 물건상세(--details) 뒤 보관(--archive) → 지난 명세서(--old)
    assert [c[-1] for c in calls if "aucs_workers.collectors.kapa_pdf" not in c] == [
        "aucs_workers.collectors.court_spec", "--soon", "--gaps", "--new", "--details", "5",
        "--archive", "--old"]  # fmt: skip
    calls.clear()
    monkeypatch.setenv("AUCS_ROLE", "main")
    monkeypatch.setattr(m, "docs_pc_alive", lambda: True)
    for f in ("_new_left", "_soon_left", "_details_left"):
        monkeypatch.setattr(m, f, lambda: True)
    m.main()
    assert "--archive" not in [c[-1] for c in calls] and "--new" in [c[-1] for c in calls]
    # 11/29: 1번 PC 는 서류 보관 몫으로 14일 안 현황조사서 빠진 사건(--gaps)
    assert "--gaps" in [c[-1] for c in calls]
    # 12/16 대표님: 1번 PC 도 감정평가서를 받음(12/15 「받지 않음」 되돌림 — 창은 시각 · 한도에 따라 뜸)
    # 12/15: 3번 PC(kapa)는 감정평가서만
    calls.clear()
    monkeypatch.setenv("AUCS_ROLE", "kapa")
    monkeypatch.setattr(m, "kapa_resting", lambda: False)
    m.main()
    assert all("aucs_workers.collectors.kapa_pdf" in c for c in calls)


def test_main_alone_takes_urgent_spec_first_within_share(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # 12/29: 서류 PC 가 없을 때 급한 명세서를 아무도 안 받았음. 시간당 법원 요청은 늘지 않아야 함
    from aucs_workers import daily_gate

    used = {"n": 0, "spec": 0}
    calls: list[tuple[str, int]] = []
    limits: list[tuple[str, float]] = []  # (단계, 마감까지 남은 초)

    def fake(cmd, env=None, **kw):  # type: ignore[no-untyped-def]
        step = int((env or {}).get("AUCS_STEP_REQ") or 0)
        calls.append((cmd[2].rsplit(".", 1)[-1], step))
        limits.append((cmd[-1], float((env or {}).get("AUCS_DEADLINE") or 0) - time.time()))
        used["n"] += min(step, used["spec"]) if cmd[2].endswith("court_spec") else step
        return 0

    monkeypatch.setattr(daily_gate, "wait_daily", lambda *a: None)
    monkeypatch.setattr(m, "LOCK", tmp_path / "lock")
    monkeypatch.setattr(m, "SERVICE", range(0, 24))
    monkeypatch.setattr(m, "role", lambda: "main")
    monkeypatch.setattr(m, "docs_pc_alive", lambda: False)
    monkeypatch.setattr(m, "start_kapa", lambda: (None, None))
    monkeypatch.setattr(m, "finish_kapa", lambda *a: None)
    monkeypatch.setattr(m, "kapa_watch", lambda: None)
    monkeypatch.setattr(m, "report_due", lambda s: None)
    monkeypatch.setattr(m, "notices_due", lambda now: False)
    monkeypatch.setattr(m, "official_due", lambda now: False)
    monkeypatch.setattr(m, "extras_open", lambda: False)
    monkeypatch.setattr(m, "_cap", lambda: 10000)
    monkeypatch.setattr(m, "pace", lambda: (3, None))
    monkeypatch.setattr(m, "court_count", lambda: used["n"])
    for f in ("_new_left", "_soon_left", "_details_left"):
        monkeypatch.setattr(m, f, lambda: True)
    monkeypatch.setattr(m.subprocess, "call", fake)
    for need in (0, 60, 999):
        used.update(n=0, spec=need)
        calls.clear()
        limits.clear()
        m.main()
        assert calls[0] == ("court_spec", 165)  # 단계 3 × 55
        assert 0 < limits[0][1] <= 30 * 60 + 5  # 명세서는 30분까지
        courts = [x for x in limits if x[0].startswith("--") or x[0].endswith("court_spec")]
        assert all(0 < left <= 60 * 60 for _, left in courts)  # 모두 다음 정각 5분 전 마감
        flags = [f for f, _ in limits if f.startswith("--")]
        if need == 0:
            assert flags.index("--soon") + 1 == flags.index("--gaps") < flags.index("--new")
        assert used["n"] <= 165 + 7
    assert [c for c, _ in calls if c == "court_docs"] == ["court_docs"]  # 몫을 다 쓰면 관심 물건만


def test_turn_end_is_five_minutes_before_the_hour() -> None:
    from datetime import datetime

    assert m.turn_end(datetime(2026, 12, 30, 9, 10)) == datetime(2026, 12, 30, 9, 55)
    assert m.turn_end(datetime(2026, 12, 30, 9, 57)) == datetime(2026, 12, 30, 10, 5)
    assert m.SPEC_MINUTES == 30


def test_close_stale_only_old_running() -> None:
    from aucs_workers.jobs import runlog

    sql: list[str] = []
    conn = type("C", (), {"execute": lambda s, q, *a: sql.append(q), "commit": lambda s: None})()
    runlog.close_stale(conn)  # type: ignore[arg-type]
    assert (
        "status = 'running'" in sql[0] and "interval '2 hours'" in sql[0] and "'stopped'" in sql[0]
    )
