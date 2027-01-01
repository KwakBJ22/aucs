"""12/25 감정평가서 글자 인식을 1번 매시에 — 쉼보다 먼저 · 법원 요청 0번 · 핫스팟 안 함 · 시간 되면 멈추고 이어서."""

import sys
from contextlib import nullcontext
from types import SimpleNamespace
from typing import Any

import pytest
from aucs_workers import pc_settings, photos
from aucs_workers.collectors import kapa_queue
from aucs_workers.collectors.polite import Polite
from aucs_workers.extract import registry_ocr
from aucs_workers.jobs import appraisal_reread as m


def test_runs_before_same_ip_rest_only_off_hotspot(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []
    hot = [True]

    def boom(*a: Any, **k: Any) -> None:
        raise AssertionError("법원 요청 길(Polite)을 탔음")

    monkeypatch.setattr(Polite, "call", boom)
    monkeypatch.setattr(Polite, "_spend", boom, raising=False)
    monkeypatch.setattr(
        m, "subprocess", SimpleNamespace(call=lambda cmd, **k: calls.append(cmd) or 0)
    )
    monkeypatch.setattr(kapa_queue, "is_hotspot", lambda: hot[0])
    monkeypatch.setattr(pc_settings, "apply", lambda: {"pc": 1, "role": "main", "ip": "1.2.3.4"})
    monkeypatch.setattr(pc_settings, "_peers", lambda ip, host: [("jieun", 2, "docs")])
    monkeypatch.setenv("AUCS_ROLE", "main")
    monkeypatch.setenv("AUCS_PC", "1")
    assert pc_settings.gate("court_hourly") == 3 and calls == []  # 핫스팟
    hot[0] = False
    assert pc_settings.gate("court_hourly") == 3  # 같은 주소 쉼이어도 읽음
    assert calls[0][-3:] == ["aucs_workers.jobs.appraisal_reread", "--minutes", "20"]
    monkeypatch.setenv("AUCS_PC", "3")
    m.hourly()
    assert len(calls) == 1  # 1번만


class Conn:
    """남은 사건 = 새 줄(ocr)이 아직 없는 것."""

    def __init__(self, cases: list[str]) -> None:
        self.cases, self.done = cases, []

    def execute(self, sql: str, args: tuple[Any, ...] = ()) -> Any:
        if "pg_try_advisory_lock" in sql:
            return SimpleNamespace(fetchone=lambda: (True,))
        if sql.startswith("insert into raw"):
            self.done.append(args[0])
        rows = [(c, f"{c}.pdf", {}) for c in self.cases if c not in self.done]
        return SimpleNamespace(fetchall=lambda: rows, fetchone=lambda: (1,))

    def commit(self) -> None:
        pass


def test_stops_after_minutes_and_continues_next_turn(monkeypatch: pytest.MonkeyPatch) -> None:
    conn, clock = Conn(["a", "b", "c", "d"]), [0.0]

    def read(raw: bytes, old: dict[str, Any]) -> dict[str, Any]:
        clock[0] += 600  # 한 건 10분
        return {"firm": None, "points": []}

    get = SimpleNamespace(get=lambda url: SimpleNamespace(status_code=200, content=b""))
    monkeypatch.setattr(m, "time", SimpleNamespace(time=lambda: clock[0]))
    monkeypatch.setattr(m, "reread", read)
    monkeypatch.setattr(m, "connect", lambda: nullcontext(conn))
    monkeypatch.setattr(m, "run", lambda *a: nullcontext(SimpleNamespace(count=0, run_id=1)))
    monkeypatch.setattr(photos, "client", lambda: get)
    monkeypatch.setattr(registry_ocr, "tesseract_cmd", lambda: "tesseract")
    monkeypatch.setattr(sys, "argv", ["x", "--minutes", "20"])
    m.main()
    assert conn.done == ["a", "b", "c"]  # 20분이 넘으면 멈춤(읽던 한 건은 끝냄)
    m.main()
    assert conn.done == ["a", "b", "c", "d"]
