"""작업 실행 기록(ops.job_runs). 실패해도 기록은 남깁니다."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

import psycopg


@dataclass
class Run:
    run_id: int
    count: int = 0
    message: str | None = None


@contextmanager
def run(conn: psycopg.Connection, job_id: str, name_ko: str) -> Iterator[Run]:
    conn.execute(
        "insert into ops.jobs (job_id, name_ko) values (%s, %s) on conflict do nothing",
        (job_id, name_ko),
    )
    row = conn.execute(
        "insert into ops.job_runs (job_id) values (%s) returning run_id", (job_id,)
    ).fetchone()
    conn.commit()
    r = Run(run_id=int(row[0]) if row else 0)
    try:
        yield r
    except Exception as e:
        args = (
            "stopped" if type(e).__name__ == "Blocked" else "failed",
            r.count,
            str(e)[:500],
            r.run_id,
        )
        try:
            conn.rollback()
            _finish(conn, args)
        except psycopg.OperationalError:
            # 11/19: DB 연결이 끊겨 죽으면 같은 연결로는 「실패」를 못 적어 「진행 중」으로 남았음 → 새 연결로 적음
            try:
                from aucs_workers.db import connect

                with connect() as c2:
                    _finish(c2, args)
            except Exception:  # noqa: BLE001 — 기록을 못 남겨도 원래 오류를 올림
                pass
        raise
    # 1/1: r.message 가 비었으면 작업이 먼저 적어 둔 글을 그대로 둠 — 12/25부터 빈 값으로 덮어써 서버 분석 「서버 · …」가
    #   지워졌고, PC 가 서버가 안 돈 줄 알고 분석을 다시 돌렸음(analyze · 감정평가서 · 자료 점검 등 7곳이 글을 따로 적음)
    conn.execute(
        "update ops.job_runs set finished_at = now(), status = 'ok', item_count = %s,"
        " message = coalesce(%s, message) where run_id = %s",
        (r.count, r.message, r.run_id),
    )
    conn.commit()


def close_stale(conn: psycopg.Connection) -> None:
    """2시간 넘게 「진행 중」인 줄 = 프로세스가 죽어 못 닫은 것(12/30)."""
    conn.execute(
        "update ops.job_runs set status = 'stopped', message = '기록 안 닫힘', finished_at = now() "
        "where status = 'running' and started_at < now() - interval '2 hours'"
    )
    conn.commit()


def _finish(conn: psycopg.Connection, args: tuple[Any, ...]) -> None:
    conn.execute(
        "update ops.job_runs set finished_at = now(), status = %s, item_count = %s, message = %s "
        "where run_id = %s",
        args,
    )
    conn.commit()
