"""시험이 이 PC 의 실제 올리기 큐(logs/kapa_upload_queue)를 올리거나 글자 인식을 띄우지 않게."""

from types import SimpleNamespace
from typing import Any

import pytest
from aucs_workers.collectors import kapa_queue, polite
from aucs_workers.jobs import appraisal_reread


@pytest.fixture(autouse=True)
def _no_real_queue(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    monkeypatch.setattr(kapa_queue, "QUEUE", tmp_path / "queue")
    monkeypatch.setattr(appraisal_reread, "subprocess", SimpleNamespace(call=lambda *a, **k: 0))


def _no_db(*a: Any, **k: Any) -> Any:
    raise RuntimeError("시험은 DB 에 붙지 않음")


@pytest.fixture(autouse=True)
def _no_real_pace(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    """시험이 이 PC 의 실제 장부 · 막힘 파일 · DB · 바깥 주소를 건드리지 않게(주소 단계 3)."""
    monkeypatch.setattr(polite, "LOGS", tmp_path / "logs")
    monkeypatch.setattr(polite, "public_ip", lambda *a, **k: "1.1.1.1")
    monkeypatch.setattr(polite, "_pace_db", _no_db)
    polite._IP.clear()
