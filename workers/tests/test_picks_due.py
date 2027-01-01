import time

from aucs_workers.jobs import analyze as A


class _Conn:
    def __init__(self, stale: bool):
        self.stale = stale

    def execute(self, sql):
        return self

    def fetchone(self):
        return (self.stale,)


def test_picks_run_when_stale_even_with_nothing_to_analyze() -> None:
    later = time.monotonic() + 200
    assert A.picks_due(_Conn(True), 0, later)
    assert not A.picks_due(_Conn(False), 0, later)  # 바뀐 것 없음
    assert not A.picks_due(_Conn(True), 3, later)  # 분석이 남음
    assert not A.picks_due(_Conn(True), 0, time.monotonic() + 10)  # 시간 모자람
