"""API 시험: DB 를 읽던 한 곳(법원별 유찰 저감률 표)을 빈 값으로 — 시험은 DB 에 붙지 않음(맨 위 conftest.py, 12/27)."""

import pytest
from aucs_api.services import items


@pytest.fixture(autouse=True)
def _no_reduction_table(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(items, "_reduction", lambda today: {})
