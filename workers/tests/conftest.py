"""시험이 이 PC 의 실제 올리기 큐(logs/kapa_upload_queue)를 올리지 않게 — 큐는 늘 빈 임시 폴더."""

from typing import Any

import pytest
from aucs_workers.collectors import kapa_queue


@pytest.fixture(autouse=True)
def _no_real_queue(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    monkeypatch.setattr(kapa_queue, "QUEUE", tmp_path / "queue")
