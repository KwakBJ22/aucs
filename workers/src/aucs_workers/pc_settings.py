"""수집 PC 설정을 DB(ops.pc_settings)에서 읽어 이 프로세스 환경변수로 씁니다(12/17 대표님 — PC 앞에서 명령 치지 않게).

PC 는 자기 이름(hostname)으로 한 줄을 찾습니다. 줄이 없으면 한 줄을 만들어 두고(대표님이 번호 · 역할을 정할 수 있게)
예전처럼 .env · setx 값대로 돕니다. 한 번 읽으면 AUCS_SETTINGS_DONE 을 남겨, 이 프로세스가 띄우는 하위 작업은 다시 묻지 않습니다.

    python -m aucs_workers.pc_settings gate <작업>   # run-job.ps1 이 부름 — 이 PC 가 그 작업을 하면 0, 쉬면 3
    python -m aucs_workers.pc_settings show          # 이 PC 이름과 읽은 설정
"""

import os
import socket
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
ROLE_JOBS_ONLY_HOURLY = {
    "docs",
    "kapa",
}  # 이 역할은 매시 차례(court_hourly)만 — 아침 묶음 · 분석 · 알림 등은 main 몫
COURT_JOBS = {
    "items",
    "results",
    "docs",
    "photos",
    "court_hourly",
}  # 법원에 묻는 작업 — 같은 주소 겹침을 가리는 대상
PEER_FRESH_MIN = 90  # 같은 주소의 다른 PC 가 이 분 안에 신호를 보냈으면 지금 묻는 중으로 봄


def hostname() -> str:
    """이 PC 이름(소문자)."""
    return socket.gethostname().strip().lower()


def _rev() -> str:
    """지금 코드의 git 커밋(짧게) — 못 알면 빈 글."""
    try:
        return subprocess.run(
            ["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=10,
        ).stdout.strip()
    except Exception:  # noqa: BLE001
        return ""


def kapa_on_today(on: Any, updated_at: datetime | None, today: date | None = None) -> bool:
    """12/24 대표님 「감정평가서는 내가 얘기할 때만 — 기본값은 꺼짐」: 켬(kapa_on)은 켠 날(updated_at 의 한국 날짜)이 오늘일 때만 켜짐.
    12/23 20:30 에 켠 것이 밤에 안 꺼져 12/24 07:51 에 창이 저절로 떴음. 다른 칸을 고쳐도 updated_at 이 바뀌니 그날 켜져 있는 것으로 봄."""
    if not on or updated_at is None:
        return False
    kst = timezone(timedelta(hours=9))
    return updated_at.astimezone(kst).date() == (today or datetime.now(kst).date())


def load() -> dict[str, Any] | None:
    """DB 에서 이 PC 의 설정 한 줄(없으면 만들고 None). DB 를 못 읽으면 None — 그때는 예전 값대로."""
    from aucs_workers.collectors.polite import public_ip
    from aucs_workers.db import connect

    host = hostname()
    ip = public_ip()  # 못 알아내면 None → 주소 칸은 그대로 둠
    try:
        with connect() as conn:
            row = conn.execute(
                """update ops.pc_settings set last_seen_at = now(), last_rev = %s,
                          last_ip = coalesce(%s::text, last_ip), last_ip_at = case when %s::text is null then last_ip_at else now() end
                   where hostname = %s
                   returning pc, role, kapa_on, kapa_cap, kapa_start, kapa_end, updated_at""",
                (_rev(), ip, ip, host),
            ).fetchone()
            if row is None:
                conn.execute(
                    "insert into ops.pc_settings (hostname, last_seen_at, last_rev) values (%s, now(), %s) on conflict do nothing",
                    (host, _rev()),
                )
            conn.commit()
    except Exception as e:  # noqa: BLE001
        print(f"   PC 설정을 못 읽음({type(e).__name__}) — 예전 값대로", flush=True)
        return None
    if row is None:
        return None
    keys = ("pc", "role", "kapa_on", "kapa_cap", "kapa_start", "kapa_end", "updated_at")
    out = {**dict(zip(keys, row, strict=True)), "ip": ip}
    out["kapa_on"] = kapa_on_today(
        out["kapa_on"], out.pop("updated_at")
    )  # apply · 차례 중 다시 읽기 모두 이 값을 씀
    return out


def apply() -> dict[str, Any] | None:
    """읽은 설정을 환경변수로 — 역할이 정해진 줄만(role 이 비어 있으면 예전 값대로)."""
    if os.environ.get("AUCS_SETTINGS_DONE"):
        return None
    s = load()
    os.environ["AUCS_SETTINGS_DONE"] = "1"
    to_env(s)
    return s


def to_env(s: dict[str, Any] | None) -> None:
    """읽은 설정 한 줄을 환경변수로(apply 와, 돌고 있는 매시 차례가 다시 읽을 때 같이 씀)."""
    if not s or not s.get("role"):
        return
    role = str(s["role"])
    if s.get("pc"):
        os.environ["AUCS_PC"] = str(s["pc"])
    if role in ("docs", "kapa"):
        os.environ["AUCS_ROLE"] = role
    else:
        os.environ["AUCS_ROLE"] = "main"  # .env 에 docs · kapa 가 남아 있어도 덮음
    os.environ["AUCS_OFF"] = "1" if role == "off" else ""
    if s.get("kapa_cap"):
        os.environ["AUCS_KAPA_CAP"] = str(s["kapa_cap"])
    else:
        os.environ.pop("AUCS_KAPA_CAP", None)
    os.environ["AUCS_KAPA_START"] = str(s.get("kapa_start") or "")
    # 감정평가서 끔 = 끝 시각 00:00(하루 종일 창을 띄우지 않음). 2번(docs)은 AUCS_KAPA_ON 날짜도 맞춰 줌
    os.environ["AUCS_KAPA_END"] = str(s.get("kapa_end") or "") if s.get("kapa_on") else "00:00"
    if role == "docs":
        os.environ["AUCS_KAPA_ON"] = date.today().isoformat() if s.get("kapa_on") else ""


def _peers(ip: str, host: str) -> list[tuple[str, int | None, str | None]]:
    """같은 바깥 주소에서 최근 신호가 있는 다른 PC (hostname, 번호, 역할)."""
    from aucs_workers.db import connect

    with connect() as conn:
        return conn.execute(
            """select hostname, pc, role from ops.pc_settings
               where last_ip = %s and hostname <> %s and last_seen_at > now() - make_interval(mins => %s)""",
            (ip, host, PEER_FRESH_MIN),
        ).fetchall()


def _yield_to(me: int | None, peers: list[tuple[str, int | None, str | None]]) -> int | None:
    """나보다 우선순위가 높은(번호가 큰) 켜진 PC 의 번호 — 없으면 None. 3번 > 2번 > 1번(번호 없으면 가장 낮음)."""
    higher = [p[1] or 0 for p in peers if p[2] != "off" and (p[1] or 0) > (me or 0)]
    return max(higher) if higher else None


def gate(job: str) -> int:
    """run-job.ps1 용 — 이 PC 가 이 작업을 하면 0, 쉬면 3."""
    s = apply()
    if (
        job == "court_hourly"
    ):  # 12/25: 같은 주소 쉼 · off 로 끝나면 미뤄 둔 감정평가서가 안 올라갔음 → 쉼 판단보다 먼저
        from aucs_workers.collectors import kapa_queue
        from aucs_workers.jobs import appraisal_reread

        kapa_queue.flush_if_any()
        appraisal_reread.hourly()  # 1번 와이파이: 글자 인식 다시 읽기 20분(법원 요청 0번)
        from aucs_workers import pc_status

        pc_status.report(count_ocr=True)  # 12/28: 쉬는 PC(off · 같은 주소)도 상태는 올림
    role = (os.environ.get("AUCS_ROLE") or "").strip().lower() if s and s.get("role") else None
    if s and s.get("role") == "off":
        print(f"이 PC({hostname()})는 수집 쉼(설정 off) — {job} 건너뜀")
        return 3
    if role in ROLE_JOBS_ONLY_HOURLY and job != "court_hourly":
        print(f"이 PC({hostname()})는 {role} 역할 — {job} 건너뜀")
        return 3
    if s and s.get("ip") and job in COURT_JOBS:
        try:
            other = _yield_to(s.get("pc"), _peers(s["ip"], hostname()))
        except Exception as e:  # noqa: BLE001
            print(f"   같은 주소 PC 를 못 찾음({type(e).__name__}) — 그대로 돎", flush=True)
            return 0
        if other:
            print(f"같은 주소({s['ip']})에서 {other}번 PC가 묻는 중 — 쉼 ({job})")
            return 3
    return 0


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "show"
    if cmd == "gate":
        sys.exit(gate(sys.argv[2] if len(sys.argv) > 2 else ""))
    s = apply()
    print(f"PC 이름 {hostname()} · 설정 {s}")
    print(
        {
            k: os.environ.get(k)
            for k in (
                "AUCS_PC",
                "AUCS_ROLE",
                "AUCS_OFF",
                "AUCS_KAPA_CAP",
                "AUCS_KAPA_START",
                "AUCS_KAPA_END",
                "AUCS_KAPA_ON",
            )
        }
    )
