"""12/24 핫스팟 데이터 줄이기 — 올리기 미룸 · 큐 올리기는 법원 요청 없음 · 캡차 그림은 막지 않음."""

from types import SimpleNamespace
from typing import Any

import pytest
from aucs_workers.collectors import browser, kapa_pdf, kapa_queue

NETSH = "    Name : Wi-Fi\n    SSID                   : {}\n    BSSID                  : aa:bb:cc\n"


def _ssid(monkeypatch: pytest.MonkeyPatch, name: str | None) -> None:
    out = NETSH.format(name).encode() if name else b""
    monkeypatch.setattr(kapa_queue.subprocess, "run", lambda *a, **k: SimpleNamespace(stdout=out))


class Conn:
    """core.appraisal_files 줄이 있는지만 흉내."""

    def __init__(self) -> None:
        self.done: set[str] = set()

    def execute(self, sql: str, args: tuple[Any, ...] = ()) -> Any:
        return SimpleNamespace(fetchone=lambda: (1,) if args and args[0] in self.done else None)


def _fake_upload(conn: Conn, calls: list[str]) -> Any:
    def up(c: Any, case_id: str, data: dict[str, Any], raw: bytes) -> bool:
        calls.append(case_id)
        conn.done.add(case_id)
        return True

    return up


def test_hotspot_queues_instead_of_upload(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    monkeypatch.setattr(kapa_queue, "QUEUE", tmp_path / "q")
    conn, calls = Conn(), []
    monkeypatch.setattr(kapa_pdf, "upload", _fake_upload(conn, calls))
    _ssid(monkeypatch, "AndroidHotspot")
    assert kapa_pdf.deliver(conn, "A-1", {"no": "1"}, b"%PDF-x" * 10) == -1
    assert calls == [] and len(list((tmp_path / "q").glob("*.pdf"))) == 1
    _ssid(monkeypatch, "HomeWifi")  # 핫스팟이 아니면 바로 올림
    assert kapa_pdf.deliver(conn, "B-2", {"no": "2"}, b"%PDF-y") == 6
    assert calls == ["B-2"]


def test_hotspot_name_prefix_and_unreadable(monkeypatch: pytest.MonkeyPatch) -> None:
    for pc, unreadable in (("1", True), ("2", False), ("3", False)):
        monkeypatch.setenv("AUCS_PC", pc)
        for name, want in (
            ("AndroidHotspot0098", True),
            ("AndroidHotspot", True),
            ("HomeWifi", False),
            ("회사_5G", False),
            (None, unreadable),
        ):
            _ssid(monkeypatch, name)
            assert kapa_queue.is_hotspot() is want, (pc, name)


def test_flush_uploads_only_off_hotspot_and_makes_no_court_request(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    from aucs_workers.collectors.polite import Polite

    monkeypatch.setattr(kapa_queue, "QUEUE", tmp_path / "q")
    conn, calls = Conn(), []
    monkeypatch.setattr(kapa_queue, "upload", _fake_upload(conn, calls))

    def boom(*a: Any, **k: Any) -> None:
        raise AssertionError("큐 올리기가 법원 요청 길(Polite)을 탔음")

    monkeypatch.setattr(Polite, "call", boom)
    monkeypatch.setattr(Polite, "_spend", boom, raising=False)
    kapa_queue.put("A-1", {"no": "1"}, b"%PDF-aaaa")
    kapa_queue.put("서울-가", {"no": "2"}, b"%PDF-b")
    kapa_queue.put("서울-나", {"no": "3"}, b"%PDF-c")  # 한글만 다른 사건이 서로 덮어쓰지 않음
    assert len(list((tmp_path / "q").glob("*.pdf"))) == 3
    _ssid(monkeypatch, "AndroidHotspot")
    assert kapa_queue.flush(conn) == (0, 0) and calls == []  # 핫스팟이면 그대로 둠
    _ssid(monkeypatch, "HomeWifi")
    assert kapa_queue.flush(conn)[0] == 3
    assert sorted(calls) == ["A-1", "서울-가", "서울-나"] and not list(
        (tmp_path / "q").glob("*")
    )  # 올리고 지움


def test_route_keeps_captcha_images_and_blocks_fonts_and_ads() -> None:
    seen: dict[str, str] = {}

    def route(url: str, rtype: str) -> str:
        r = SimpleNamespace(request=SimpleNamespace(url=url, resource_type=rtype, method="POST"))
        r.abort = lambda: seen.__setitem__(url, "abort")
        r.continue_ = lambda: seen.__setitem__(url, "go")
        ctx = SimpleNamespace(route=lambda pat, h: h(r))
        browser.save_data(ctx, keep_images=("kapanet", "google", "gstatic", "recaptcha"))
        return seen[url]

    assert route("https://www.kapanet.or.kr/captcha/img?x=1", "image") == "go"
    assert route("https://www.google.com/recaptcha/api2/payload?k=1", "image") == "go"
    assert route("https://www.gstatic.com/recaptcha/x.png", "image") == "go"
    assert route("https://www.courtauction.go.kr/a/b.woff2", "font") == "abort"
    assert route("https://www.courtauction.go.kr/a/b.mp4", "media") == "abort"
    assert route("https://www.google-analytics.com/collect", "script") == "abort"
    assert route("https://www.googletagmanager.com/gtm.js", "script") == "abort"


def test_queue_uploads_before_same_ip_rest(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    # 12/25 1번: 「같은 주소 — 쉼」으로 끝나 큐 94건이 안 올라갔음 — 쉬더라도 올림. 법원 요청 0번, 핫스팟이면 안 올림
    from contextlib import nullcontext

    from aucs_workers import db, pc_settings
    from aucs_workers.collectors.polite import Polite

    conn, calls = Conn(), []
    conn.commit = lambda: None  # type: ignore[attr-defined]
    monkeypatch.setattr(db, "connect", lambda: nullcontext(conn))
    monkeypatch.setattr(kapa_queue, "upload", _fake_upload(conn, calls))
    monkeypatch.setattr(pc_settings, "apply", lambda: {"pc": 1, "role": "main", "ip": "1.2.3.4"})
    monkeypatch.setattr(pc_settings, "_peers", lambda ip, host: [("jieun", 2, "docs")])
    monkeypatch.setenv("AUCS_ROLE", "main")
    monkeypatch.setenv("AUCS_PC", "1")

    def boom(*a: Any, **k: Any) -> None:
        raise AssertionError("법원 요청 길(Polite)을 탔음")

    monkeypatch.setattr(Polite, "call", boom)
    monkeypatch.setattr(Polite, "_spend", boom, raising=False)
    kapa_queue.put("A-1", {"no": "1"}, b"%PDF-a")
    _ssid(monkeypatch, "AndroidHotspot0098")
    assert pc_settings.gate("court_hourly") == 3 and calls == []
    _ssid(monkeypatch, "HomeWifi")
    assert pc_settings.gate("items") == 3 and calls == []  # 올리기는 매시 차례에서만
    assert pc_settings.gate("court_hourly") == 3 and calls == ["A-1"]
