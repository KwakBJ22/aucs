"""주소(공인 IP)마다 법원 속도 단계 올리기 · 수집 보고 줄 (12/27 대표님 — 간격 · 막힘은 collectors/polite.py).

어제 막힘 없이 그 주소로 실제로 물었으면 무사한 날 +1, 3일이면 한 단계 올림(최대 3). 올리는 길은 여기 하나뿐.
"""

from datetime import date, timedelta
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from aucs_workers.collectors.polite import MAX_LEVEL
from aucs_workers.db import connect

CLEAN_DAYS, KEEP_DAYS = 3, 7


def next_level(
    level: int, clean: int, block: date | None, days: dict[str, Any], today: date
) -> tuple[int, int, dict[str, Any]]:
    """(단계, 무사한 날, days) — 어제 하루를 한 번만 셈(days[어제]["counted"]). 순수 함수."""
    y = (today - timedelta(days=1)).isoformat()
    day = dict(days.get(y) or {})
    old = (today - timedelta(days=KEEP_DAYS)).isoformat()
    days = {k: v for k, v in days.items() if k >= old}
    if (
        not day.get("n")
        or day.get("counted")
        or day.get("blocks")
        or block == today - timedelta(days=1)
    ):
        return level, clean, days
    days[y] = {**day, "counted": True}
    clean += 1
    if clean >= CLEAN_DAYS:
        return min(MAX_LEVEL, level + 1), 0, days
    return level, clean, days


def raise_levels(today: date | None = None) -> None:
    """아침 묶음 시작 때 주소마다."""
    with connect() as conn:
        today = today or conn.execute("select current_date").fetchone()[0]  # type: ignore[index]
        rows = conn.execute(
            "select ip, level, clean_days, last_block_date, days from ops.addr_pace"
        ).fetchall()
        for ip, level, clean, block, days in rows:
            up, clean, days = next_level(level, clean, block, days, today)
            conn.execute(
                "update ops.addr_pace set level = %s, clean_days = %s, days = %s, updated_at = now() where ip = %s",
                (up, clean, Jsonb(days), ip),
            )
            if up != level:
                print(f"   {ip} 단계 {level} → {up}(사흘 무사)", flush=True)
        conn.commit()


def line(ip: str, level: int, block: date | None, day: dict[str, Any]) -> str:
    """수집 보고 한 줄."""
    return (
        f"{ip} 단계 {level} · 1분 최대 {day.get('peak', 0)}번 · 그 속도 {day.get('run', 0)}분 · 막힘 {day.get('blocks', 0)}회"
        f" · 요청 {day.get('n', 0):,}번" + (f" · 마지막 막힘 {block:%m/%d}" if block else "")
    )


def over(day: dict[str, Any]) -> bool:
    return int(day.get("peak") or 0) > int(day.get("lv") or MAX_LEVEL)


def report_lines(conn: psycopg.Connection[Any], day: date) -> list[str]:
    """주소마다 그날 한 줄 — 1분 최대가 단계를 넘었으면 관리자 빨간 불. 표가 아직 없으면 그 말 한 줄."""
    from aucs_workers.ops_watch import tell_admins

    if conn.execute("select to_regclass('ops.addr_pace')").fetchone() == (None,):
        return ["주소 단계 표가 아직 없음(이주 0106 적용 전)"]
    out = []
    for ip, level, block, days in conn.execute(
        "select ip, level, last_block_date, days from ops.addr_pace order by ip"
    ).fetchall():
        d = dict(days.get(day.isoformat()) or {})
        out.append(line(ip, level, block, d))
        if over(d):
            tell_admins(
                conn,
                f"addr_over:{ip}:{day}",
                f"{ip} {day:%m/%d} 1분 최대 {d['peak']}번 — 단계 {d['lv']} 를 넘음",
            )
    return out or ["기록 없음"]
