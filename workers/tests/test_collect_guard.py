"""수집 기준 지킴이(12/20 대표님 「매번 고쳐도 나중에 리셋돼 엄한 짓」) — docs/ops/collect-standard.md 3 · 5절.

이 시험이 빨간불이면 기준을 깨는 고침이다. 숫자를 바꿔야 한다면 먼저 대표님께 여쭙고
collect-standard.md(와 프로젝트 문서 수집기준.md)를 고친 뒤 여기 값을 같이 고친다.
"""

import os
import time

import pytest
from aucs_workers.collectors import polite as m
from aucs_workers.collectors.polite import DailyLimitReached, Polite

# 안정적으로 돌았던 값(1번이 몇 주 막힘 없이 돈 값) — 12/19 서류 PC 는 상한 없이 시간 550~640번을 내 6번 막힘
HOUR_MAX, MIN_MAX, MIN_AFTER_BLOCK, DAY_FLOOR = 450, 20, 10, 10000


def test_limits_not_above_stable_level() -> None:
    from aucs_workers.jobs import court_hourly

    assert m.DOCS_HOUR_MAX <= HOUR_MAX
    assert court_hourly.PC1_HOUR_SHARE <= HOUR_MAX
    assert all(v <= HOUR_MAX for v in m.PC_HOUR_MAX.values())
    assert m.MIN_MAX_ALL <= MIN_MAX and m.DOCS_MIN_MAX <= MIN_MAX
    assert m.MIN_MAX_AFTER_BLOCK <= MIN_AFTER_BLOCK
    assert m.CAP_MIN == DAY_FLOOR  # 12/14 대표님: 하루 한도는 10,000 아래로 내리지 않음
    assert m.LIST_GAP_SEC >= 20.0  # 12/23 대표님: 5 → 20초(3번이 목록만 143번 넘기다 막힘)
    assert m.COURT_REST_SEC >= 120.0


def test_no_pc_without_day_limit(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # 서류 PC(docs)도 하루 한도를 넘지 않음 — 「상한 없는 PC」를 두지 않음
    monkeypatch.setattr(m, "LOGS", tmp_path)
    monkeypatch.setenv("AUCS_ROLE", "docs")
    monkeypatch.setitem(m.SITE_DAY_MAX, "court", 3)
    monkeypatch.setattr(m, "CAP_MIN", 3)
    p = Polite(sleep=lambda s: None, jitter=False, hourly=False)
    p.gap = 0
    with pytest.raises(DailyLimitReached):
        for _ in range(10):
            p.call(lambda: {"ok": True}, "시험 문건송달")


def test_one_kapa_window_per_pc(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # 감정평가서 창은 PC 마다 하나 — 다른 창의 「받는 중」 표시가 살아 있으면 매시 차례가 새로 띄우지 않음(12/19 겹침)
    from aucs_workers.collectors import kapa_pdf
    from aucs_workers.jobs import court_hourly

    lock = tmp_path / "kapa_assist.lock"
    monkeypatch.setattr(kapa_pdf, "ASSIST_LOCK", lock)
    lock.write_text(str(os.getpid() + 1), encoding="utf-8")
    assert kapa_pdf.window_alive()
    os.utime(lock, (time.time() - kapa_pdf.LOCK_FRESH_SEC - 5,) * 2)
    assert not kapa_pdf.window_alive()  # 30분 넘게 묵은 표시는 죽은 창
    assert court_hourly.KAPA_DAY_WINDOW  # 매시 닫았다 다시 띄우지 않음(캡차를 풀자마자 닫혔음)


def test_requests_only_on_main_pc(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # 관리자 요청(아침 묶음 등)은 main PC 만 가져감 — 12/20 docs PC 가 가져가 「끝」으로 버렸음
    import aucs_workers.pc_settings as ps
    from aucs_workers.jobs import requests as r

    claimed: list[str] = []

    class Conn:
        def __enter__(self):  # type: ignore[no-untyped-def]
            claimed.append("claim")
            raise RuntimeError("claim")

        def __exit__(self, *a):  # type: ignore[no-untyped-def]
            return False

    monkeypatch.setattr(ps, "apply", lambda: os.environ.__setitem__("AUCS_ROLE", "docs"))
    monkeypatch.setattr(r, "connect", lambda: Conn())
    monkeypatch.setattr(r, "queue_docs", lambda: None)
    for name in ("registry_ocr", "appraisal_ocr"):
        monkeypatch.setattr(f"aucs_workers.jobs.{name}.main", lambda: None, raising=False)
    monkeypatch.setenv("AUCS_ROLE", "docs")
    r.main()
    assert claimed == []


def test_blocked_pc_no_kapa_same_day_even_on_other_internet(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # 12/20 대표님 「같은 PC 라서 감평서 오늘은 받지 마」: 법원에 막힌 PC 는 인터넷(주소)을 바꿔도 그날 감정평가서를 받지 않음
    from aucs_workers.collectors import kapa_pdf

    blocked = tmp_path / "court_blocked.txt"
    blocked.write_text("2026-12-20 06:21 문건송달\nip 1.1.1.1\n", encoding="utf-8")
    monkeypatch.setattr(kapa_pdf, "COURT_BLOCKED", blocked)
    monkeypatch.setattr(kapa_pdf, "_NOW_IP", "2.2.2.2")  # 지금은 다른 인터넷
    assert kapa_pdf.court_blocked_today()


def _gate_with(monkeypatch, me_pc: int, peers: list) -> tuple[int, str]:  # type: ignore[no-untyped-def,type-arg]
    # DB · 법원 없이 가짜 값으로 gate 를 돌림 — peers 는 같은 주소에서 90분 안에 신호가 있는 다른 PC (hostname, 번호, 역할)
    import aucs_workers.pc_settings as ps

    monkeypatch.setattr(ps, "apply", lambda: {"pc": me_pc, "role": "main", "ip": "1.2.3.4"})
    monkeypatch.setenv("AUCS_ROLE", "main")
    monkeypatch.setattr(ps, "_peers", lambda ip, host: peers)
    return ps.gate("court_hourly"), ""


def test_same_ip_lower_pc_rests(monkeypatch, capsys) -> None:  # type: ignore[no-untyped-def]
    # 12/20 13:23 1번 · 2번이 같은 주소에서 함께 물어 둘 다 막힘 — 같은 주소 · 둘 다 켜짐이면 1번이 쉼
    code, _ = _gate_with(monkeypatch, 1, [("jieun", 2, "docs")])
    assert code == 3
    assert "같은 주소(1.2.3.4)에서 2번 PC가 묻는 중 — 쉼" in capsys.readouterr().out
    assert _gate_with(monkeypatch, 2, [("desktop-a9u3gt4", 1, "main")])[0] == 0  # 우선순위 높은 쪽은 돎


def test_other_ip_or_peer_off_both_run(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # 다른 주소면 peers 가 비어 둘 다 돎 · 같은 주소라도 상대 역할이 off 면 돎
    assert _gate_with(monkeypatch, 1, [])[0] == 0
    assert _gate_with(monkeypatch, 1, [("jieun", 2, "off")])[0] == 0


def test_same_ip_peer_silent_over_90min_runs(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # 상대가 90분 넘게 신호 없음 → _peers 조회(last_seen_at > now() - 90분)가 걸러 비어 옴 → 돎. 조회의 90분 기준도 못박음
    import inspect

    import aucs_workers.pc_settings as ps

    assert ps.PEER_FRESH_MIN == 90 and "last_seen_at > now()" in inspect.getsource(ps._peers)
    assert _gate_with(monkeypatch, 1, [])[0] == 0


def _watch(monkeypatch, tmp_path, *, was, now_on, blocked=False, alive=False, t=1000.0):  # type: ignore[no-untyped-def]
    # 돌고 있는 매시 차례가 설정을 다시 읽을 때 감정평가서 창 띄우기가 몇 번 불리는지 — DB · 법원 없이 가짜 값으로
    from aucs_workers.collectors import kapa_pdf
    from aucs_workers.jobs import court_hourly as ch

    calls: list[int] = []
    blk = tmp_path / "blk.txt"
    if blocked:
        blk.write_text("x", encoding="utf-8")
    monkeypatch.setattr(kapa_pdf, "COURT_BLOCKED", blk)
    monkeypatch.setattr(kapa_pdf, "window_alive", lambda: alive)
    monkeypatch.setattr(ch, "kapa_resting", lambda: False)
    monkeypatch.setattr(ch, "role", lambda: "main")
    monkeypatch.setattr(kapa_pdf, "KAPA_START", (0, 0))
    monkeypatch.setattr(kapa_pdf, "KAPA_END", None)
    monkeypatch.setattr(kapa_pdf, "_kapa_start", lambda: (0, 0))
    monkeypatch.setattr(kapa_pdf, "_kapa_end", lambda: None)
    monkeypatch.setattr(ch.subprocess, "Popen", lambda *a, **k: calls.append(1) or object())
    st = {"at": 0.0, "on": was}
    s = {"pc": 1, "role": "main", "kapa_on": now_on}
    ch.kapa_watch(st, t, lambda: s, None)
    ch.kapa_watch(st, t + 60, lambda: s, None)  # 10분 안 — 다시 읽지 않음
    ch.kapa_watch(st, t + 700, lambda: s, None)  # 켜져 있는 채로 또 읽어도 다시 띄우지 않음
    return len(calls)


def test_midrun_kapa_on_opens_window_once(monkeypatch, tmp_path) -> None:  # type: ignore[no-untyped-def]
    # 12/21 07:18 켰는데 돌던 차례가 몰랐음 — 꺼짐 → 켜짐이면 창을 한 번만 띄움
    assert _watch(monkeypatch, tmp_path, was=False, now_on=True) == 1


def test_midrun_kapa_on_not_when_blocked_or_window_alive_or_off(monkeypatch, tmp_path) -> None:  # type: ignore[no-untyped-def]
    assert _watch(monkeypatch, tmp_path, was=False, now_on=True, blocked=True) == 0  # 법원이 그날 막은 PC
    assert _watch(monkeypatch, tmp_path, was=False, now_on=True, alive=True) == 0  # 창이 이미 떠 있음
    assert _watch(monkeypatch, tmp_path, was=True, now_on=False) == 0  # 켜짐 → 꺼짐은 새로 띄우지 않기만
    assert _watch(monkeypatch, tmp_path, was=True, now_on=True) == 0  # 처음부터 켜져 있었으면 건드리지 않음


def _loaded(monkeypatch, on: bool, days_ago: int):  # type: ignore[no-untyped-def]
    # DB 줄을 가짜로: pc_settings.load() 가 돌려주는 값 · to_env 가 쓰는 환경변수를 봄
    from datetime import datetime, timedelta, timezone

    from aucs_workers import db, pc_settings
    from aucs_workers.collectors import polite

    at = datetime.now(timezone(timedelta(hours=9))) - timedelta(days=days_ago)
    row = (2, "docs", on, None, None, "16:00", at)

    class Conn:
        def __enter__(self):  # type: ignore[no-untyped-def]
            return self

        def __exit__(self, *a):  # type: ignore[no-untyped-def]
            return False

        def execute(self, *a, **k):  # type: ignore[no-untyped-def]
            return type("R", (), {"fetchone": lambda s: row})()

        def commit(self) -> None:
            pass

    monkeypatch.setattr(db, "connect", lambda: Conn())
    monkeypatch.setattr(polite, "public_ip", lambda: None)
    s = pc_settings.load()
    pc_settings.to_env(s)
    return s


def test_kapa_on_only_the_day_it_was_turned_on(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # 12/24 대표님 「기본값은 꺼짐」: 12/23 20:30 에 켠 것이 12/24 07:51 에 저절로 창을 띄웠음 — 어제 켠 것이 켜짐으로 읽히면 빨간불
    import os

    for k in ("AUCS_PC", "AUCS_ROLE", "AUCS_OFF", "AUCS_KAPA_CAP", "AUCS_KAPA_START", "AUCS_KAPA_END", "AUCS_KAPA_ON"):
        monkeypatch.setenv(k, "")  # 끝나면 원래대로
    s = _loaded(monkeypatch, True, 1)
    assert s is not None and s["kapa_on"] is False
    assert os.environ["AUCS_KAPA_END"] == "00:00" and os.environ["AUCS_KAPA_ON"] == ""
    s = _loaded(monkeypatch, True, 0)
    assert s is not None and s["kapa_on"] is True
    assert os.environ["AUCS_KAPA_END"] == "16:00" and os.environ["AUCS_KAPA_ON"] != ""
    s = _loaded(monkeypatch, False, 0)
    assert s is not None and s["kapa_on"] is False
    assert os.environ["AUCS_KAPA_END"] == "00:00"


def test_kapa_role_exception_once_after_court_rest(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # 12/26 대표님: 감정평가서만 받는 PC(kapa)는 법원 막힘 쉬는 시간 뒤 그날도 받음(하루 한 번) · docs · main 은 그대로 안 받음
    from datetime import timedelta

    from aucs_workers.collectors import kapa_pdf

    blocked = tmp_path / "court_blocked.txt"
    blocked.write_text("막힘\n", encoding="utf-8")
    monkeypatch.setattr(m, "LOGS", tmp_path)
    monkeypatch.setattr(kapa_pdf, "COURT_BLOCKED", blocked)
    monkeypatch.setattr(kapa_pdf, "KAPA_EXCEPT", tmp_path / "kapa_except.txt")
    real_now = m.now_kst
    later = lambda: real_now() + timedelta(hours=5)  # noqa: E731 — 쉬는 시간(최대 4시간)이 끝난 뒤

    monkeypatch.setenv("AUCS_ROLE", "kapa")
    assert kapa_pdf.court_stops_kapa()  # 쉬는 시간 안
    monkeypatch.setattr(m, "now_kst", later)
    for role in ("docs", "main", ""):
        monkeypatch.setenv("AUCS_ROLE", role)
        assert kapa_pdf.court_stops_kapa()
    monkeypatch.setenv("AUCS_ROLE", "kapa")
    assert not kapa_pdf.court_stops_kapa()
    assert not kapa_pdf.court_stops_kapa()  # 같은 막힘 — 창을 다시 띄워도 이어 받음
    os.utime(blocked, (blocked.stat().st_mtime + 1,) * 2)  # 예외 중 또 막힘
    assert kapa_pdf.court_stops_kapa()
