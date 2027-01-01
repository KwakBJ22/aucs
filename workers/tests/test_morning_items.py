"""12/23: 법원 목록 20초에 한 쪽 · 법원 사이 2분 · 아침 물건 목록은 2번 PC, 없거나 막혔으면 3번 · 막힘 기록 PC 번호."""

import json
import subprocess
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from aucs_workers.collectors import court_site, polite
from aucs_workers.jobs import court_hourly as ch
from aucs_workers.jobs import daily


class Clock:
    """가짜 시계 — 쉬면 그만큼 시간이 감. asked = 법원에 물은 (때, 이름)."""

    def __init__(self, start: datetime) -> None:
        self.t0, self.start, self.t = start.timestamp(), start, start.timestamp()
        self.asked: list[tuple[float, str]] = []

    def sleep(self, s: float) -> None:
        self.t += max(0.0, s)

    def now(self) -> datetime:
        return self.start + timedelta(seconds=self.t - self.t0)


def fake_court(
    monkeypatch: Any, tmp_path: Any, clock: Clock, pages: dict[str, int], req_sec: float = 0.5
) -> None:
    """법원 대신 가짜 화면 — 법원 코드마다 정한 쪽 수를 돌려줌. 장부 · 시계도 가짜."""
    monkeypatch.setattr(polite, "LOGS", tmp_path)
    monkeypatch.setattr(polite, "now_kst", clock.now)
    monkeypatch.setattr(
        polite,
        "time",
        SimpleNamespace(time=lambda: clock.t, monotonic=lambda: clock.t, sleep=clock.sleep),
    )

    class Page:
        def goto(self, *a: Any, **k: Any) -> None:
            clock.sleep(5)

        def evaluate(self, js: str, args: list[Any]) -> dict[str, Any]:
            clock.asked.append((clock.t, args[0]))
            clock.sleep(req_sec)
            return {"ok": True, "total": pages[args[0]] * 50, "rows": [{}] * 50}

    class Play:
        def __enter__(self) -> Any:
            return self

        def __exit__(self, *a: Any) -> None: ...

    browser = SimpleNamespace(new_page=lambda: Page(), close=lambda: None)
    monkeypatch.setattr("playwright.sync_api.sync_playwright", lambda: Play())
    monkeypatch.setattr(court_site, "launch_chrome", lambda p, headless=True: browser)


def test_list_pages_20s_apart_and_2min_between_courts(monkeypatch, tmp_path) -> None:  # type: ignore[no-untyped-def]
    clock = Clock(datetime(2026, 12, 24, 6, 0))
    fake_court(monkeypatch, tmp_path, clock, {"A": 5, "B": 3})
    for results in (True, False):  # 매각결과 · 물건 목록 둘 다 같은 길
        p = polite.Polite(sleep=clock.sleep, hourly=False)
        list(court_site.fetch_pages({"A": "의정부", "B": "고양"}, p, results=results))
    gaps = [(b[0] - a[0], a[1] == b[1]) for a, b in zip(clock.asked, clock.asked[1:], strict=False)]
    assert len(clock.asked) == 16
    assert all(g >= 20 for g, _ in gaps)
    assert all(g >= 120 for g, same in gaps if not same) and sum(not same for _, same in gaps) == 3


def test_block_record_pc_follows_aucs_pc(monkeypatch, tmp_path) -> None:  # type: ignore[no-untyped-def]
    # 3번(main)이 막힘 기록에 「1번 PC」로 적고 있었음 — 막힘 기록 · 하루 장부 모두 AUCS_PC 를 따름
    monkeypatch.setattr(polite, "LOGS", tmp_path)
    monkeypatch.setenv("AUCS_ROLE", "main")
    for n in ("1", "2", "3"):
        monkeypatch.setenv("AUCS_PC", n)
        polite.record_block("court", "시험", "의정부 28쪽", 200, "")
        polite.Polite(sleep=lambda s: None, jitter=False)._spend()
        assert (
            json.loads((tmp_path / "court_budget.json").read_text(encoding="utf-8"))["pc"]
            == f"{n}번 PC"
        )
    rows = [
        json.loads(x)
        for x in (tmp_path / polite.BLOCK_LOG).read_text(encoding="utf-8").splitlines()
    ]
    assert [r["pc"] for r in rows] == ["1번 PC", "2번 PC", "3번 PC"]


def test_decide() -> None:
    assert daily.decide("ok", True) == daily.decide("ok", False) == "done"
    assert (
        daily.decide("running", True) == daily.decide("running", False) == "wait"
    )  # 어느 PC 든 받는 중이면 겹치지 않음
    assert daily.decide("none", True) == "wait"  # 2번이 살아 있음 — 3번은 부르지 않음
    assert daily.decide("none", False) == "take"  # 2번이 없거나 같은 주소
    assert daily.decide("stopped", True) == "take"  # 2번이 그날 막힘


@pytest.fixture
def step(monkeypatch):  # type: ignore[no-untyped-def]
    """items_step 을 가짜 시계로 — looks 를 차례로 보여 주고(마지막 값은 되풀이) 부른 명령을 모음."""
    st = SimpleNamespace(calls=[], late=0, released=0, hang=False)
    clock = Clock(datetime(2026, 12, 24, 7, 0))

    def popen(cmd: list[str]) -> Any:
        st.calls.append(cmd)

        def wait(timeout: float | None = None) -> int:
            if st.hang and timeout is not None:
                raise subprocess.TimeoutExpired(cmd, timeout)
            return 0

        return SimpleNamespace(wait=wait)

    monkeypatch.setattr(daily.subprocess, "Popen", popen)
    monkeypatch.setattr(daily, "_late", lambda until: setattr(st, "late", st.late + 1))

    def go(*looks: str) -> tuple[int, Any]:
        seq = list(looks)
        return daily.items_step(["items"], datetime(2026, 12, 24, 8, 30), lambda: setattr(st, "released", st.released + 1),
                                lambda: seq.pop(0) if len(seq) > 1 else seq[0], clock.now, clock.sleep)  # fmt: skip

    st.go, st.clock = go, clock
    return st


def test_main_waits_while_docs_pc_collects(step) -> None:  # type: ignore[no-untyped-def]
    assert step.go("wait", "wait", "done") == (0, None)
    assert step.calls == [] and step.late == 0 and step.released == 1


def test_main_takes_over_when_docs_pc_gone_or_blocked(step) -> None:  # type: ignore[no-untyped-def]
    step.go("take")
    assert step.calls == [["items"]]
    step.go("wait", "take")  # 2번이 받다가 막힘
    assert step.calls == [["items"]] * 2 and step.late == 0


def test_main_goes_on_with_alert_after_0830(step) -> None:  # type: ignore[no-untyped-def]
    assert step.go("wait") == (0, None)
    assert step.calls == [] and step.late == 1 and step.clock.now() >= datetime(2026, 12, 24, 8, 30)


def test_own_collection_past_0830_keeps_running_behind(step) -> None:  # type: ignore[no-untyped-def]
    step.hang = True
    code, proc = step.go("take")
    assert code == 0 and proc.wait() == 0 and step.late == 1


@pytest.mark.parametrize(
    ("state", "blocked", "called"),
    [
        ("none", False, 1),
        ("stopped", False, 1),
        ("ok", False, 0),
        ("running", False, 0),
        ("none", True, 0),
    ],
)
def test_docs_pc_collects_items_once(monkeypatch, tmp_path, state, blocked, called) -> None:  # type: ignore[no-untyped-def]
    calls: list[list[str]] = []

    class Conn:
        def __enter__(self) -> Any:
            return self

        def __exit__(self, *a: Any) -> None: ...

    monkeypatch.setattr("aucs_workers.db.connect", lambda: Conn())
    monkeypatch.setattr(daily, "items_state", lambda conn: state)
    monkeypatch.setattr(ch, "ITEMS_LAST_HOUR", 24)
    monkeypatch.setattr(ch, "extra_blocked", lambda: blocked)
    monkeypatch.setattr(ch, "LOCK", tmp_path / "lock")
    monkeypatch.setattr(
        ch.subprocess,
        "Popen",
        lambda cmd: calls.append(cmd) or SimpleNamespace(wait=lambda timeout: 0),
    )
    ch.morning_items()
    assert len(calls) == called and all(
        c[-2:] == ["aucs_workers.collectors.court_items", "--resume"] for c in calls
    )


def test_resume_from_last_touched_court() -> None:
    from aucs_rules.courts import COURTS
    from aucs_workers.collectors.court_items import left_courts

    def conn(got: dict[str, int]) -> Any:
        return SimpleNamespace(
            execute=lambda sql: SimpleNamespace(fetchall=lambda: list(got.items()))
        )

    codes = list(COURTS)
    assert list(left_courts(conn({}))) == codes
    # 12/23: 의정부(여섯째) 28쪽에서 막힘 → 의정부부터
    assert list(left_courts(conn({cd: i for i, cd in enumerate(codes[:6])}))) == codes[5:]
