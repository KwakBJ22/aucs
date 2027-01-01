"""원천 사이트 예의 규칙을 한 곳에서 강제합니다.

11/4 법원이 집 IP 를 「비정상 IP」로 막음 → 더 느리고 적게:
- 요청 사이 2.5초 + 0~1초 흔들림, 사건 사이 6초 + 0~3초 (줄이지 않음)
- 12/27 대표님: 법원 요청 사이 = 60 ÷ 그 주소(공인 IP) 단계 초(ops.addr_pace, 새 주소 3 · 최대 3). 막히면 그날 끝 ·
  다음 날 한 단계 내려 다시, 사흘 무사하면 올림(jobs/addr_pace). 1분 20 · 시간 450 · 목록 20초 · 2·4시간 쉼은 이것이 대신함
- 법원 전체 하루 요청 한도(모든 수집기 합): logs/court_budget.json 에 그날 센 수를 함께 씀
- 11/4 저녁 「하루 종일 고르게」: 한도를 법원 서비스 시간(06~24시, 18시간)으로 나눠 시간마다 몫만 씀
  (아침 목록 수집처럼 한 번에 끝내야 하는 것은 hourly=False). 한도는 고정이 아님 —
  3일 연속 막히지 않으면 20% 올리고, 막히면 20% 내림(11/20 — 법원이 견디는 만큼만, 2,500번은 시작점일 뿐)
- 이상 응답은 3번까지만 다시 시도, 그래도 이상하면 전체 중단하고 logs/court_blocked.txt 를 남김 → 그날은 더 묻지 않음
- 하루 한도를 넘기면 중단
- 차단 기록 파일에 「until YYYY-MM-DD HH:MM」 줄이 있으면 그때까지 법원에 아예 묻지 않음(손으로 적는 것)
"""

import json
import math
import os
import random
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

REQUEST_GAP_SEC = 2.5
CASE_GAP_SEC = 6.0
RETRIES = 3
# 11/21 · 11/22: 법원 요청이 「Failed to fetch」(연결 끊김)로 죽어 전국 보관 · 서류 보관 단계가 통째로 빠졌음
# → 연결 끊김만 1분 · 2분 쉬고 다시(모든 법원 수집기 공통). 막힘 · 한도는 그대로.
FETCH_TRIES, FETCH_WAIT_SEC = 3, 60.0
# 12/23 대표님: 목록은 법원 하나를 다 넘기면 COURT_REST_SEC 쉬고 다음 법원(모든 수집기 합 — 장부 list_ts · list_court)
COURT_REST_SEC = 120.0
# 12/27 대표님: 막히는 까닭은 늘 요청이 많아서 — 주소마다 1분 속도 단계(요청 사이 60 ÷ 단계 초). 기록된 막힘 8번의 직전 1분은
#   모두 7~12번. 막히면 그날만 쉬고 한 단계 내림. SEED 는 단계 처음 값만 — 막힌 날은 DB 와 실제로 막힌 기록에서만.
DEFAULT_LEVEL, MAX_LEVEL = 3, 3  # 12/31 대표님: 최대 4 → 3(회사 주소가 단계 4 첫날 막힘)
BUSY_EXIT = (
    75  # 앞 차례가 도는 중이라 아무것도 안 하고 끝낸 수집기의 끝 코드(run-job.ps1 도 같은 값)
)
SEED: dict[str, int] = {"222.117.242.156": 3, "125.178.70.62": 2}
IP_KEEP_SEC = 600
MIN_KEEP = 15  # 1분마다 요청 수를 최근 15분 남김(막혔을 때 직전 10분을 봄)
BLOCK_LOG = "court_block_history.jsonl"  # 막힐 때마다 한 줄 — 답 원문 · 직전 10분 · 함께 돈 작업
BLOCK_MSG = (
    "차단되었습니다",
    "차단 되었습니다",
    "비정상적인 접속",
    "비정상적인 접근",
    "해당 IP",
    "해당IP",
)
# 12/22 대표님: 남는 시간 채우기(서류 보관 · 지난 명세서 · 전국 목록)는 PC 마다 하루 합 이 숫자까지만(법원 요청 수, 하루 장부로 셈) ·
#   그날 막힌 적이 있으면 안 함 — 12/22 2번(집) 14:55 · 20:36 이 서류 보관을 직전 10분 매분 10번 쉬지 않고 하다 막혔음. 숫자는 여기 한 곳.
EXTRA_DAY_MAX = 300


def pc_no() -> int:
    """12/16 대표님 「1 · 2 · 3번 모두 수집」: PC 번호 — 환경변수 AUCS_PC(1 · 2 · 3, ops.pc_settings 의 자기 번호). 없으면 예전대로(docs = 2번, 아니면 1번)."""
    v = (os.environ.get("AUCS_PC") or "").strip()
    if v in ("1", "2", "3"):
        return int(v)
    role = (os.environ.get("AUCS_ROLE") or "").strip().lower()
    return {"docs": 2, "kapa": 3}.get(role, 1)  # 12/15 다른 창: AUCS_ROLE=kapa 도 3번


SITE_DAY_MAX = {
    "court": 10000
}  # 12/14: 하한과 같게(처음 2,500)  # 시작 한도(하루 요청 수, 모든 수집기 합) — 사건 하나에 6~7번
# 12/14 대표님: 막혔다고 한도를 크게 깎지 않음 — 하루 10,000번 아래로는 내리지 않음(12/13 하루에 6번 깎여 15,924 → 2,948)
CAP_MIN, CAP_MAX = 10000, 20000
# 11/18 대표님: 무사한 날 7일 → 3일마다 20% 올림(막힘은 요청 속도 탓이었음 — 간격은 그대로)
# 11/20 대표님: 막혀도 1~2시간이면 풀림(법원 문의) — 너무 조심하지 말고, 막히면 조금만 낮춤(40% → 20%)
GROW_AFTER_DAYS, GROW, SHRINK = 3, 1.2, 0.8
SERVICE_HOURS = 18  # 법원 06:00~24:00
LOGS = Path(__file__).resolve().parents[4] / "logs"
# 11/21: 관리자 요청(5분 작업)으로 돈 전국 보관이 장부에 세계 표준시 「03」·「04」시로 적힘 — 프로세스 시계와
# 상관없이 날짜 · 시간 몫 · 막힘 시각은 늘 한국 시각으로 셈(한국은 서머타임 없음).
KST = timezone(timedelta(hours=9))


_real_sleep = time.sleep


def now_kst() -> datetime:
    """한국 시각(시간대 없는 값 — 막힘 파일에 적힌 시각과 바로 견줌)."""
    return datetime.now(KST).replace(tzinfo=None)


class Blocked(Exception):
    """원천이 이상하게 답함 → 그날 수집을 멈춥니다."""


class DailyLimitReached(Exception):
    """하루 한도에 닿음."""


def _block_file(site: str) -> Path:
    return LOGS / f"{site}_blocked.txt"


def _budget_file(site: str) -> Path:
    return LOGS / f"{site}_budget.json"


def roll(b: dict[str, Any], today: str, start_cap: int) -> dict[str, Any]:
    """하루가 바뀌면 센 수를 0으로 — 어제 안 막혔으면 무사한 날 +1, 3일 모이면 한도 20% 올림.

    파일 날짜가 오늘보다 뒤면(시계가 늦은 곳 — UTC 인 대화창 VM 이 한국 0~9시에 읽을 때) 날이 바뀐 것으로
    보지 않음(11/18 사고: 두 날짜가 번갈아 써서 셈이 0이 되고 한도가 몇 분 만에 20,000 까지 오름).
    그래서 한도는 날짜가 앞으로 바뀔 때 한 번만 오름."""
    if b.get("date") == today or str(b.get("date") or "") > today:
        b.setdefault("cap", start_cap)
        b.setdefault("hours", {})
        return b
    cap = max(CAP_MIN, int(b["cap"])) if b.get("cap") and b.get("date") else start_cap
    ok = int(b.get("ok_days") or 0)
    if b.get("date") and not b.get("blocked"):
        ok += 1
        if ok >= GROW_AFTER_DAYS:
            cap, ok = min(CAP_MAX, int(cap * GROW)), 0
    return {
        "date": today,
        "count": 0,
        "hours": {},
        "cap": min(CAP_MAX, cap),
        "ok_days": ok,
        "blocked": False,
    }


def read_until(text: str) -> datetime | None:
    """차단 기록의 「until 2026-11-10 09:00」 줄 → 그 시각. 없으면 None(순수 함수)."""
    for line in text.splitlines():
        if line.startswith("until "):
            try:
                return datetime.strptime(line[6:].strip(), "%Y-%m-%d %H:%M")
            except ValueError:
                return None
    return None


# 이 수집기 이름(단계별 요청 수) — 「court_docs --archive」처럼 모듈 이름과 -- 옵션
STEP = " ".join([Path(sys.argv[0]).stem] + [a for a in sys.argv[1:] if a.startswith("--")])


def _keep_history(site: str, b: dict[str, Any]) -> None:
    """날이 바뀔 때 어제 장부를 한 줄 남김(11/23 — 장부는 날마다 새로 써서 지난날 시간별 수를 몰랐음).
    여러 수집기가 같이 바꾸면 같은 날이 두 줄 남을 수 있음 — 읽을 때 날짜로 하나만."""
    try:
        LOGS.mkdir(exist_ok=True)
        with (LOGS / f"{site}_budget_history.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(b, ensure_ascii=False) + "\n")
    except OSError:
        pass


def _save(f: Path, b: dict[str, Any]) -> None:
    """한 번에 바꿔 씀(임시 파일 → 바꿔치기) — 쓰는 도중 다른 수집기가 빈 파일을 읽지 않게."""
    LOGS.mkdir(exist_ok=True)
    tmp = f.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(b), encoding="utf-8")
    for _ in range(10):
        try:
            os.replace(tmp, f)
            return
        except PermissionError:  # 윈도에서 다른 수집기가 막 읽는 중
            time.sleep(0.1)
    tmp.unlink(missing_ok=True)


def hour_share(cap: int) -> int:
    """한 시간에 쓸 몫 — 하루 한도를 서비스 시간으로 나눔."""
    return math.ceil(cap / SERVICE_HOURS)


def public_ip(timeout: float = 5.0) -> str | None:
    """이 PC 의 바깥 인터넷 주소(12/16 — 막힌 때의 주소를 적어 두려고). 못 알면 None."""
    import urllib.request

    try:
        with urllib.request.urlopen("https://api.ipify.org", timeout=timeout) as r:
            ip = r.read().decode("ascii", "replace").strip()
        return ip if 7 <= len(ip) <= 45 else None
    except Exception:  # noqa: BLE001
        return None


def req_kind(what: str) -> str:
    """요청 갈래 — 목록(쪽 넘기기) · 물건상세 · 서류(나머지)."""
    if "쪽" in what:
        return "목록"
    if "물건상세" in what:
        return "물건상세"
    if "감정평가서" in what or "KAPA" in what:
        return "감정평가서"
    return "서류"


def _locks() -> dict[str, str]:
    """막힌 때 함께 돌던 작업(잠금 파일이 30분 안에 바뀐 것)."""
    out: dict[str, str] = {}
    for name in ("court_hourly.lock", "court_daily.lock", "kapa_assist.lock", "court_daily.done"):
        f = LOGS / name
        try:
            if f.exists() and time.time() - f.stat().st_mtime < 1800:
                out[name] = datetime.fromtimestamp(f.stat().st_mtime, KST).strftime("%H:%M:%S")
        except OSError:
            pass
    return out


def record_block(
    site: str, why: str, what: str, status: Any, msg: str, extra: dict[str, Any] | None = None
) -> None:
    """12/14: 막힐 때마다 logs/court_block_history.jsonl 에 한 줄 — 다음에 막히면 바로 원인을 셈.
    답 원문 · 이 PC · 단계 · 직전 10분 1분마다(단계 · 갈래별) · 그날 갈래별 · 이번 시간 수 · 함께 돈 작업."""
    try:
        b = (
            json.loads(_budget_file(site).read_text(encoding="utf-8"))
            if SITE_DAY_MAX.get(site)
            else {}
        )
    except Exception:  # noqa: BLE001
        b = {}
    mins = dict(b.get("mins") or {})
    last10 = {k: mins[k] for k in sorted(mins)[-10:]}
    row = {
        "at": f"{now_kst():%Y-%m-%d %H:%M:%S}", "pc": f"{pc_no()}번 PC", "site": site,
        "why": why, "what": what, "step": STEP, "status": status, "msg": str(msg or "")[:600],
        "day_count": b.get("count"), "day_kinds": b.get("kinds"), "hour": b.get("hours", {}).get(f"{now_kst():%H}"),
        "last10": last10, "per_min": {k: sum(v.values()) for k, v in last10.items()}, "running": _locks(),
        "cap": b.get("cap"), "blocks_today": b.get("blocks"), **(extra or {}),
    }  # fmt: skip
    try:
        LOGS.mkdir(exist_ok=True)
        with (LOGS / BLOCK_LOG).open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        pass
    print(
        f"   막힘 기록: {why} · {what} · 직전 1분마다 {row['per_min']} · 답 {row['msg'][:160]}",
        flush=True,
    )


_IP: dict[str, Any] = {}  # 바깥 주소 기억(IP_KEEP_SEC)


def _pace_file() -> tuple[Path, dict[str, Any]]:
    """이 PC 가 마지막으로 읽은 주소 단계 · 막힌 날 — DB 를 못 읽어도 지키려고."""
    f = LOGS / "addr_pace.json"
    try:
        return f, dict(json.loads(f.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return f, {}


def current_ip() -> str:
    """지금 바깥 주소 — 못 알아내면 마지막으로 알던 주소(모른다고 단계 · 쉼이 풀리지 않게)."""
    if not _IP or time.monotonic() - _IP["at"] > IP_KEEP_SEC:
        if ip := public_ip():
            _IP.update(ip=ip, at=time.monotonic())
    return str(_IP.get("ip") or _pace_file()[1].get("last") or "?")


def _pace_db(ip: str, day: str | None, stats: dict[str, Any] | None) -> tuple[int, date | None]:
    """ops.addr_pace 의 그 주소 줄(없으면 만듦) — day 가 있으면 그날 요청 셈도 함께 적음."""
    from psycopg.types.json import Jsonb

    from aucs_workers.db import connect

    with connect() as conn:
        level, block = SEED.get(ip, DEFAULT_LEVEL), None
        conn.execute(
            "insert into ops.addr_pace (ip, level, last_block_date) values (%s, %s, %s) on conflict do nothing",
            (ip, level, block),
        )
        row = conn.execute(
            """update ops.addr_pace set updated_at = now(),
                      days = case when %s::jsonb is null then days else days || jsonb_build_object(%s::text, %s::jsonb) end
               where ip = %s returning level, last_block_date""",
            (Jsonb(stats) if stats else None, day or "", Jsonb(stats) if stats else None, ip),
        ).fetchone()
        conn.commit()
    assert row is not None
    return int(row[0]), row[1]


def pace(
    ip: str | None = None, day: str | None = None, stats: dict[str, Any] | None = None
) -> tuple[int, date | None]:
    """그 주소(기본: 지금 주소)의 (단계, 마지막 막힌 날)."""
    own = ip is None
    ip = ip or current_ip()
    f, known = _pace_file()
    local = dict(known.get(ip) or {})
    seed_level = SEED.get(ip, DEFAULT_LEVEL)
    try:
        level, block = _pace_db(ip, day, stats)
    except Exception as e:  # noqa: BLE001 — DB 를 못 읽으면 이 PC 가 아는 값으로
        print(f"   주소 단계를 DB 에서 못 읽음({type(e).__name__}) — 이 PC 값으로", flush=True)
        level, block = int(local.get("level") or seed_level), None
    mine = date.fromisoformat(local["block"]) if local.get("block") else None
    block = max((d for d in (block, mine) if d), default=None)
    level = max(1, min(MAX_LEVEL, level))
    known[ip] = {"level": level, "block": block.isoformat() if block else None}
    if own:
        known["last"] = ip
    _save(f, known)
    return level, block


def resting(block: date | None) -> bool:
    """막힌 그날(한국 날짜)만 — 그 주소로 묻지 않음(12/27 대표님: 다음 날은 한 단계 내려 다시)."""
    return block is not None and block >= now_kst().date()


def address_resting() -> bool:
    return resting(pace()[1])


def mark_address_block(what: str) -> None:
    """법원 · KAPA 가 막음 → 이 PC 는 그날 끝(막힘 파일), 이 주소도 그날 끝 · 한 단계 내림(하루 한 번만)."""
    ip = current_ip()
    level, block = pace()
    today = now_kst().date()
    LOGS.mkdir(exist_ok=True)
    _block_file("court").write_text(
        f"{now_kst():%Y-%m-%d %H:%M} {what}\nip {ip}\n", encoding="utf-8"
    )
    if block != today:
        level = max(1, level - 1)
    f, known = _pace_file()
    known[ip] = {"level": level, "block": today.isoformat()}
    _save(f, known)
    try:
        from aucs_workers.db import connect

        with connect() as conn:
            conn.execute(
                """insert into ops.addr_pace as a (ip, level, last_block_date, note) values (%s, %s, %s, %s)
                   on conflict (ip) do update set level = greatest(1, a.level - 1), clean_days = 0,
                          last_block_date = excluded.last_block_date, note = excluded.note, updated_at = now()
                   where a.last_block_date is distinct from excluded.last_block_date""",
                (ip, level, today, what[:200]),
            )
            conn.commit()
    except Exception as e:  # noqa: BLE001 — 이 PC 값(addr_pace.json)은 적혔으므로 이 PC 는 지킴
        print(f"   주소 막힘을 DB 에 못 적음({type(e).__name__})", flush=True)
    # 그날 막힘 수(수집 보고)
    bf = _budget_file("court")
    with _locked(bf):
        try:
            b = json.loads(bf.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        stats = b.get("addr", {}).get(ip)
        if not stats:
            return
        stats["blocks"] = int(stats.get("blocks") or 0) + 1
        _save(bf, b)
    pace(day=b["date"], stats=stats)


@contextmanager
def _locked(f: Path) -> Iterator[None]:
    """장부를 읽고 쓰는 동안 잠금 — 수집기 둘이 같은 차례를 잡아 간격이 겹치지 않게."""
    LOGS.mkdir(exist_ok=True)
    lock = f.with_suffix(".lock")
    for _ in range(600):  # 30초 넘게 남은 잠금은 죽은 수집기의 것
        try:
            os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            break
        except (FileExistsError, PermissionError):
            _real_sleep(0.05)
    try:
        yield
    finally:
        lock.unlink(missing_ok=True)


@contextmanager
def only_one() -> Iterator[bool]:
    """이 PC 의 법원 수집기 잠금 — 잡았으면 True. 프로세스가 죽으면 운영체제가 풀어 줌(남는 잠금 없음)."""
    LOGS.mkdir(exist_ok=True)
    with (LOGS / "court_collector.lock").open("a+b") as fh:
        fh.seek(0)
        try:
            if sys.platform == "win32":
                import msvcrt

                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        yield True  # 파일을 닫으면 잠금이 풀림


def solo(name: str, main: Callable[[], None]) -> None:
    """12/31 대표님: 한 PC 에서 법원 수집기는 하나만 — 이미 돌고 있으면 기다리지 않고 「건너뜀」을 적고 끝냄."""
    with only_one() as got:
        if got:
            main()
            return
    print(f"앞 차례가 도는 중 — {name} 건너뜀", flush=True)
    try:
        from aucs_workers.db import connect

        # 따로 둔 작업 이름 — 수집기마다의 마지막 상태(물건 목록 판단 · 빨간 불)를 건드리지 않게
        with connect() as conn:
            conn.execute(
                "insert into ops.jobs (job_id, name_ko) values ('court_skip', '법원 수집 건너뜀(앞 차례)') on conflict do nothing"
            )
            conn.execute(
                "insert into ops.job_runs (job_id, status, finished_at, item_count, message)"
                " values ('court_skip', 'skipped', now(), 0, %s)",
                (f"{pc_no()}번 PC {name} — 앞 차례가 도는 중",),
            )
            conn.commit()
    except Exception as e:  # noqa: BLE001 — 기록을 못 해도 건너뛰는 것은 그대로(이주 0109 전)
        print(f"   건너뜀 기록 못 함({type(e).__name__})", flush=True)
    sys.exit(BUSY_EXIT)


def _count(b: dict[str, Any], ip: str, level: int, at: datetime) -> dict[str, Any]:
    """주소마다 그날 셈: 요청 수 · 1분 최대 · 그 속도가 이어진 가장 긴 분 · 그날 가장 높던 단계."""
    a = b.setdefault("addr", {}).setdefault(
        ip, {"n": 0, "peak": 0, "run": 0, "lv": level, "blocks": 0}
    )
    minute = at.hour * 60 + at.minute
    if a.get("min") != minute:
        a["min"], a["min_n"] = minute, 0
    a["min_n"] += 1
    a["n"] += 1
    a["lv"] = max(a["lv"], level)
    if a["min_n"] > a["peak"]:
        a.update(peak=a["min_n"], run=1, cur=1, top=minute)
    elif a["min_n"] == a["peak"]:
        a["cur"] = a["cur"] + 1 if a["top"] == minute - 1 else 1
        a["top"], a["run"] = minute, max(a["run"], a["cur"])
    out: dict[str, Any] = a
    return out


class Polite:
    def __init__(
        self,
        daily_limit: int | None = None,
        sleep: Callable[[float], None] = time.sleep,
        site: str | None = "court",
        jitter: bool = True,
        hourly: bool = True,
        gap: float | None = None,
    ):
        # 요청 간격(초) — 전국 보관은 천천히(11/23, 2.5 → 5초)
        self.gap = max(REQUEST_GAP_SEC, gap or 0.0)
        self.daily_limit = daily_limit
        self.count = 0
        self._sleep = sleep
        self._last = 0.0
        self.site = site
        self._jitter = jitter
        self.hourly = hourly
        self._started = time.time()  # 12/14: 다른 수집기가 이 뒤에 막히면 이 수집기도 멈춤
        # 매시 작업(court_hourly)이 단계마다 시간 몫을 나눠 줌 — 한 단계가 몫을 다 써서 뒤 단계가 굶지 않게(11/5)
        step = os.environ.get("AUCS_STEP_REQ")
        self.step_max = int(step) if step and step.isdigit() else None
        if site:
            f = _block_file(site)
            if f.exists():
                until = read_until(f.read_text(encoding="utf-8"))
                if until is not None and now_kst() < until:
                    raise Blocked(f"{site} 오래 막힘 — {until:%m-%d %H:%M} 까지 묻지 않음 ({f})")
                if datetime.fromtimestamp(f.stat().st_mtime, KST).date() == now_kst().date():
                    raise Blocked(f"{site} 이 오늘 막음 — 그날은 더 묻지 않음 ({f})")
            if site == "court" and address_resting():
                raise Blocked(f"{site} 이 오늘 막은 주소 — 내일 다시")

    def _j(self, n: float) -> float:
        return random.uniform(0, n) if self._jitter else 0.0

    def _load(self) -> tuple[Path, dict[str, Any]]:
        f = _budget_file(self.site or "")
        b: dict[str, Any] = {}
        for _ in range(
            5
        ):  # 다른 수집기가 쓰는 찰나에 읽으면 비어 보임(11/5 아침 0바이트) — 잠깐 뒤 다시
            try:
                b = json.loads(f.read_text(encoding="utf-8"))
                break
            except FileNotFoundError:
                break
            except Exception:  # noqa: BLE001
                time.sleep(0.2)
        today = now_kst().date().isoformat()
        new = roll(b, today, SITE_DAY_MAX.get(self.site or "", 0))
        if b.get("date") and str(b["date"]) < today and new.get("date") == today:
            _keep_history(self.site or "", b)
        return f, new

    def _spend(self, kind: str = "서류", what: str = "") -> None:
        """사이트 전체 하루 한도와 이번 시간 몫(수집기 여럿이 함께 씀)."""
        if not SITE_DAY_MAX.get(self.site or ""):
            return
        ip = current_ip()
        level, block = pace()
        if self.site == "court" and resting(block):
            raise Blocked(f"{self.site} 이 오늘 막은 주소 — 내일 다시")
        court = what.rsplit(" ", 1)[0]  # 「의정부 28쪽」 → 의정부
        with _locked(_budget_file(self.site or "")):
            f, b = self._load()
            cap = int(b["cap"])
            if b["count"] >= cap:  # 12/20: 어느 PC 도 하루 한도(10,000 하한)를 넘지 않음
                raise DailyLimitReached(f"{self.site} 하루 전체 한도 {cap}번")
            # 보낼 차례를 먼저 잡고(장부 last_ts) 잠금을 푼 뒤 그때까지 잠 — 수집기 여럿 합으로 60 ÷ 단계 초에 한 번
            now = time.time()
            last = float(b.get("last_ts") or 0)
            slot = max(now, last + max(self.gap, 60 / level)) if last - now < 3600 else now
            if kind == "목록" and b.get("list_court") not in (None, court):  # 법원이 바뀌면 2분 쉼
                slot = max(slot, float(b.get("list_ts") or 0) + COURT_REST_SEC)
            at = now_kst() + timedelta(seconds=slot - now)
            hh = f"{at:%H}"
            if self.hourly and b["hours"].get(hh, 0) >= hour_share(cap):
                raise DailyLimitReached(
                    f"{self.site} 이번 시간 몫 {hour_share(cap)}번 — 다음 시간에 이어서"
                )
            b["count"] += 1
            b["hours"][hh] = b["hours"].get(hh, 0) + 1
            by = b.setdefault("by", {})  # 11/23: 단계별 요청 수(날마다 history 에 남음)
            by[STEP] = by.get(STEP, 0) + 1
            kinds = b.setdefault(
                "kinds", {}
            )  # 12/14: 그날 갈래별(목록 · 물건상세 · 서류 · 감정평가서)
            kinds[kind] = kinds.get(kind, 0) + 1
            mins = b.setdefault("mins", {})  # 12/14: 1분마다 단계 · 갈래별 — 최근 MIN_KEEP 분
            mm = mins.setdefault(f"{at:%H:%M}", {})
            sk = f"{STEP} | {kind}"
            mm[sk] = mm.get(sk, 0) + 1
            for k in sorted(mins)[:-MIN_KEEP]:
                mins.pop(k, None)
            if kind == "목록":
                b["list_ts"], b["list_court"] = slot, court
            stats = _count(b, ip, level, at)
            b["pc"] = f"{pc_no()}번 PC"
            b["last_ts"] = slot
            _save(f, b)
        if slot > now:
            self._sleep(slot - now)
        pace(day=b["date"], stats=stats)

    def _shrink(self) -> int:
        """막힘 → 한도 20% 내리고 무사한 날 0부터(11/20 40% → 20%). 그날 센 수를 돌려줌."""
        if not SITE_DAY_MAX.get(self.site or ""):
            return 0
        f, b = self._load()
        # 12/14: 깎기는 그날 처음 막혔을 때 한 번만(12/13 같은 날 6번 깎였음) · 하한 CAP_MIN
        cap = int(b["cap"]) if b.get("blocked") else max(CAP_MIN, int(int(b["cap"]) * SHRINK))
        b.update(cap=cap, ok_days=0, blocked=True, blocks=int(b.get("blocks") or 0) + 1)
        _save(f, b)
        return int(b.get("count") or 0)

    def _run(self, fn: Callable[[], dict[str, Any]], what: str) -> dict[str, Any]:
        for n in range(1, FETCH_TRIES + 1):
            try:
                return fn()
            except Exception as e:  # noqa: BLE001 — 플레이라이트 오류는 모양이 여럿
                if n == FETCH_TRIES or "Failed to fetch" not in str(e):
                    raise
                print(
                    f"   {what} 연결 끊김 — {FETCH_WAIT_SEC * n:.0f}초 뒤 다시({n}/{FETCH_TRIES - 1})",
                    flush=True,
                )
                self._sleep(FETCH_WAIT_SEC * n)
                self._spend(req_kind(what), what)
        raise AssertionError("닿지 않음")

    def call(self, fn: Callable[[], dict[str, Any]], what: str) -> dict[str, Any]:
        """fn 은 {"ok": bool, ...} 을 돌려주는 요청 한 번."""
        if self.daily_limit is not None and self.count >= self.daily_limit:
            raise DailyLimitReached(f"하루 한도 {self.daily_limit}건")
        if (
            self.step_max is not None and self.count >= self.step_max
        ):  # 매시 작업이 단계마다 나눠 준 몫
            raise DailyLimitReached(f"이 단계 몫 {self.step_max}번 — 다음 단계로")
        dl = os.environ.get("AUCS_DEADLINE")
        if dl and time.time() >= float(dl):  # 2번 PC: 다음 차례 전에 끝냄
            raise DailyLimitReached("이번 차례 시간 끝 — 다음 차례에 이어서")
        if self.site:  # 12/14: 이 수집기가 시작한 뒤 다른 수집기가 막혔으면 더 묻지 않음(12/13 막힌 뒤에도 몇 시간 두드렸음)
            bf0 = _block_file(self.site)
            try:
                if bf0.exists() and bf0.stat().st_mtime > self._started:
                    raise Blocked(f"{self.site} 이 방금 막음(다른 수집기) — 멈춤 ({bf0})")
            except OSError:
                pass
        kind = req_kind(what)
        res: dict[str, Any] = {}
        for attempt in range(RETRIES):
            gap = self.gap + self._j(1.0) - (time.monotonic() - self._last)
            if gap > 0:
                self._sleep(gap)
            self._spend(kind, what)
            res = self._run(fn, what)
            self._last = time.monotonic()
            self.count += 1
            msg = str(res.get("msg") or "")
            blocked_msg = any(
                m in msg for m in BLOCK_MSG
            )  # 12/13: 막힘 답이 status 200 으로 와 ok 로 보일 수 있음
            if res.get("ok") and not blocked_msg:
                return res
            if blocked_msg or "비정상" in msg:  # 「비정상 IP」 — 다시 시도하지 않고 바로 멈춤
                break
            self._sleep(3.0 * (attempt + 1))
        if self.site:
            msg = str(res.get("msg") or "")
            why = (
                "법원 차단 답"
                if any(m in msg for m in BLOCK_MSG) or "비정상" in msg
                else f"응답 이상 {RETRIES}번"
            )
            record_block(
                self.site, why, what, res.get("status"), msg or str(res)[:600], {"kind": kind}
            )
            day_count = self._shrink()
            LOGS.mkdir(exist_ok=True)
            bf = _block_file(self.site)
            line = f"{now_kst():%Y-%m-%d %H:%M} {what} (그날 {day_count}번째에 막힘)\n"
            if why == "법원 차단 답":
                mark_address_block(what)  # 이 주소는 그날 끝 · 한 단계 내림
            else:  # 차단 글이 없는 이상 응답 — 이 PC 만 그날 끝
                bf.write_text(line, encoding="utf-8")
        raise Blocked(
            f"{what}: 응답 이상 (status {res.get('status')}) {str(res.get('msg', ''))[:120]}"
        )

    def between_cases(self) -> None:
        self._sleep(CASE_GAP_SEC + self._j(3.0))
