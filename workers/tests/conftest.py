"""시험이 이 PC 의 실제 올리기 큐(logs/kapa_upload_queue)를 올리거나 글자 인식을 띄우지 않게."""

from types import SimpleNamespace
from typing import Any

import pytest
from aucs_workers.collectors import kapa_queue
from aucs_workers.jobs import appraisal_reread


@pytest.fixture(autouse=True)
def _no_real_queue(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    monkeypatch.setattr(kapa_queue, "QUEUE", tmp_path / "queue")
    monkeypatch.setattr(appraisal_reread, "subprocess", SimpleNamespace(call=lambda *a, **k: 0))
