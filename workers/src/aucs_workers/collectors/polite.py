"""원천 사이트 예의 규칙을 한 곳에서 강제합니다.

11/4 법원이 집 IP 를 「비정상 IP」로 막음 → 더 느리고 적게:
- 요청 사이 2.5초 + 0~1초 흔들림, 사건 사이 6초 + 0~3초 (줄이지 않음)
- 법원 전체 하루 요청 한도(모든 수집기 합): logs/court_budget.json 에 그날 센 수를 함께 씀
- 11/4 저녁 「하루 종일 고르게」: 한도를 법원 서비스 시간(06~24시, 18시간)으로 나눠 시간마다 몫만 씀
  (아침 목록 수집처럼 한 번에 끝내야 하는 것은 hourly=False). 한도는 고정이 아님 —
  3일 연속 막히지 않으면 20% 올리고, 막히면 20% 내림(11/20 — 법원이 견디는 만큼만, 2,500번은 시작점일 뿐)
- 이상 응답은 3번까지만 다시 시도, 그래도 이상하면 전체 중단하고 logs/court_blocked.txt 를 남김
  → 그 뒤 2시간(같은 날 또 막히면 4시간)은 법원 수집기가 켜지자마자 멈춤. 풀렸으면 이 파일을 지우면 됨
  (11/20 법원 문의: 막히면 1~2시간 뒤 풀림 — 1시간 만에 다시 묻다 또 막히면 한도가 한 번 더 깎여서 2시간부터)
- 하루 한도를 넘기면 중단
- 11/9 오래 막힘: 차단 기록 파일에 「until YYYY-MM-DD HH:MM」 줄이 있으면 그때까지 법원에 아예 묻지 않음.
  그 뒤 첫 요청이 하루 한 번의 「풀렸나」 확인 — 또 막히면 24시간 뒤로 다시 미룸(풀릴 때까지 하루 1번만 접속)
"""

import json
import math
import os
import random
import sys
import time
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

REQUEST_GAP_SEC = 2.5
CASE_GAP_SEC = 6.0
RETRIES = 3
# 11/21 · 11/22: 법원 요청이 「Failed to fetch」(연결 끊김)로 죽어 전국 보관 · 서류 보관 단계가 통째로 빠졌음
# → 연결 끊김만 1분 · 2분 쉬고 다시(모든 법원 수집기 공통). 막힘 · 한도는 그대로.
FETCH_TRIES, FETCH_WAIT_SEC = 3, 60.0
# 11/23 대표님: 한 시간에 모든 수집기 합이 이보다 많으면 다음 시간까지 기다림 — 막히지 않은 11/22 의 가장 많은 시간(07시)
# 매시 작업은 원래 시간 몫(하루 한도 ÷ 18)이 있으므로 이것은 아침 묶음 · 전국 보관처럼 몫 없이 도는 것에 걸림
HOUR_MAX_ALL = 861
# 12/13 대표님(성공 · 실패를 나눠 봄): 한도를 올린 날 막힌 적은 없음(12/9~12/12 하루 6,600~8,000번 · 시간 768번 무사).
#   막힌 것은 모두 겹침 · 몰림 — 11/4 여러 수집 겹침 · 11/9 확인 조회 몰림 · 12/13 깨어난 PC 작업 넷이 8분에 265번(분당 33번).
#   → 하루 · 시간 한도는 그대로 늘려 가고, 모든 수집기 합으로 1분 20번(수집기 하나 평소 속도 — 2.5초 + 사건 사이 6초)만 넘지 않음.
#   그날 막혔으면 1분 10번.
MIN_MAX_ALL, MIN_MAX_AFTER_BLOCK = 20, 10
# 12/14 대표님 「막히면 원인을 확실히」: 진짜 차단 답 6번이 모두 목록 쪽 넘기기(전국 목록 4 · 매각결과 1)에서 —
#   목록 요청은 모든 수집기 합으로 5초에 한 번까지(전국 목록이 이미 쓰는 간격)
# 12/23 대표님: 3번(회사)이 아침 목록만 143번(1분 10번 · 14분 쉬지 않고) 넘기다 06:14 막힘 → 20초에 한 쪽,
#   법원 하나를 다 넘기면 COURT_REST_SEC 쉬고 다음 법원(모든 수집기 합 — 장부 list_ts · list_court)
LIST_GAP_SEC = 20.0
COURT_REST_SEC = 120.0
MIN_KEEP = 15  # 1분마다 요청 수를 최근 15분 남김(막혔을 때 직전 10분을 봄)
BLOCK_LOG = "court_block_history.jsonl"  # 막힐 때마다 한 줄 — 답 원문 · 직전 10분 · 함께 돈 작업
BLOCK_MSG = ("차단되었습니다", "차단 되었습니다", "비정상적인 접속", "비정상적인 접근", "해당 IP", "해당IP")
# 11/26 대표님: 2번 PC(AUCS_ROLE=docs)는 하루 한도 · 시간 몫에 닿아도 멈추지 않음 — 언제 막히는지 재 보려고.
#   요청 간격(2.5초 + 흔들림 · 사건 사이 6초)은 그대로. 막히면 지금처럼 멈추고 차단 기록 줄에 그날 센 수를 남김.
#   한 차례가 다음 차례(매시 10분)를 넘지 않게 AUCS_DEADLINE(epoch 초)까지만 돎 — court_hourly.docs_main.
# 12/20 대표님 「어제 수집 프로그램을 잘못 고쳤네」: 12/19 서류 PC(2 · 3번)가 서류를 한 시간 내내 물어 시간당 550~640번 ·
#   하루 2,900~6,000번에서 6번 막힘(12:15 · 14:14 · 15:25 · 22:15 · 23:10 · 12/20 06:10). 전에는 지난 명세서가 시간을 써서 저절로 느렸음.
#   → 서류 PC 도 시간당 DOCS_HOUR_MAX 번에서 이번 차례를 끝내고(다음 시간에 이어서), 1분 몫은 DOCS_MIN_MAX(몰아 묻지 않게 고르게)
# 12/20 08:37 대표님 「숫자만 낮춘다고 안정적인 게 아니다 — 과도하게 요청한 게 문제. 안정적으로 돌았던 수준까지만」:
#   1번이 몇 주 막힘 없이 돈 값(시간 450 · 1분 20 · 하루 한도 10,000 하한)과 같게. 12/19 는 이 상한이 없어 시간 550~640번을 종일 냄
DOCS_HOUR_MAX = 450
DOCS_MIN_MAX = 20
# 12/25 대표님: 2번(집)만 시간 250번으로 사흘 시험(11~15시 매시 450번 · 1분 7~8번 다섯 시간 뒤 15:34 막힘) — 여기 없는 PC 는 450 그대로.
#   1분 몫은 시간 상한 ÷ 60 의 1.5배(250 → 6번)
PC_HOUR_MAX = {"2": 250}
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


def uncapped() -> bool:
    return (os.environ.get("AUCS_ROLE") or "").strip().lower() == "docs"


SITE_DAY_MAX = {"court": 10000}  # 12/14: 하한과 같게(처음 2,500)  # 시작 한도(하루 요청 수, 모든 수집기 합) — 사건 하나에 6~7번
# 12/14 대표님: 막혔다고 한도를 크게 깎지 않음 — 하루 10,000번 아래로는 내리지 않음(12/13 하루에 6번 깎여 15,924 → 2,948)
CAP_MIN, CAP_MAX = 10000, 20000
# 11/18 대표님: 무사한 날 7일 → 3일마다 20% 올림(막힘은 요청 속도 탓이었음 — 간격은 그대로)
# 11/20 대표님: 막혀도 1~2시간이면 풀림(법원 문의) — 너무 조심하지 말고, 막히면 조금만 낮춤(40% → 20%)
GROW_AFTER_DAYS, GROW, SHRINK = 3, 1.2, 0.8
SERVICE_HOURS = 18  # 법원 06:00~24:00
# 막히면 쉬는 시간(11/4 저녁): 1시간 → 같은 날 또 막히면 2시간 → 4시간까지. 다시 시작할 때는 새 브라우저(새 세션)이고
# 한도는 막힐 때마다 20% 낮춤(11/20). 법원 막힘은 IP 보다 세션(쿠키) 단위라는 다른 수집기의 실측을 따름.
BLOCK_BASE_HOURS, BLOCK_MAX_HOURS = 2, 4
LOGS = Path(__file__).resolve().parents[4] / "logs"
# 11/21: 관리자 요청(5분 작업)으로 돈 전국 보관이 장부에 세계 표준시 「03」·「04」시로 적힘 — 프로세스 시계와
# 상관없이 날짜 · 시간 몫 · 막힘 시각은 늘 한국 시각으로 셈(한국은 서머타임 없음).
KST = timezone(timedelta(hours=9))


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
    return {"date": today, "count": 0, "hours": {}, "cap": min(CAP_MAX, cap), "ok_days": ok, "blocked": False}


DAILY_CHECK_HOURS = 24


def read_until(text: str) -> datetime | None:
    """차단 기록의 「until 2026-11-10 09:00」 줄 → 그 시각. 없으면 None(순수 함수)."""
    for line in text.splitlines():
        if line.startswith("until "):
            try:
                return datetime.strptime(line[6:].strip(), "%Y-%m-%d %H:%M")
            except ValueError:
                return None
    return None


def pause_hours(blocks_today: int) -> int:
    """그날 몇 번째 막힘인지 → 쉬는 시간(2·4시간)."""
    return min(BLOCK_MAX_HOURS, BLOCK_BASE_HOURS * 2 ** max(0, blocks_today - 1))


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


def record_block(site: str, why: str, what: str, status: Any, msg: str, extra: dict[str, Any] | None = None) -> None:
    """12/14: 막힐 때마다 logs/court_block_history.jsonl 에 한 줄 — 다음에 막히면 바로 원인을 셈.
    답 원문 · 이 PC · 단계 · 직전 10분 1분마다(단계 · 갈래별) · 그날 갈래별 · 이번 시간 수 · 함께 돈 작업."""
    try:
        b = json.loads(_budget_file(site).read_text(encoding="utf-8")) if SITE_DAY_MAX.get(site) else {}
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
    print(f"   막힘 기록: {why} · {what} · 직전 1분마다 {row['per_min']} · 답 {row['msg'][:160]}", flush=True)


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
            until = read_until(f.read_text(encoding="utf-8")) if f.exists() else None
            if until is not None:
                if now_kst() < until:
                    raise Blocked(f"{site} 오래 막힘 — {until:%m-%d %H:%M} 까지 묻지 않음 ({f})")
                # 지난 뒤 첫 요청이 하루 한 번의 확인(막혀 있으면 call 이 24시간 뒤로 다시 미룸)
            elif f.exists():
                at = datetime.fromtimestamp(f.stat().st_mtime, KST).replace(tzinfo=None)
                hours = pause_hours(self._blocks_today())
                if now_kst() - at < timedelta(hours=hours):
                    raise Blocked(
                        f"{site} 이 {at:%m-%d %H:%M} 에 막음 — {hours}시간 쉼 ({f} 를 지우면 다시 시작)"
                    )

    def _blocks_today(self) -> int:
        if not SITE_DAY_MAX.get(self.site or ""):
            return 1
        try:
            b = json.loads(_budget_file(self.site or "").read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return 1
        return int(b.get("blocks") or 1) if b.get("date") == now_kst().date().isoformat() else 1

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
        f, b = self._load()
        court = what.rsplit(" ", 1)[0]  # 「의정부 28쪽」 → 의정부
        if kind == "목록":  # 12/14 · 12/23: 목록 요청은 모든 수집기 합으로 20초에 한 쪽, 법원이 바뀌면 2분 쉼
            gap = LIST_GAP_SEC if b.get("list_court") in (None, court) else COURT_REST_SEC
            lw = gap - (time.time() - float(b.get("list_ts") or 0))
            if lw > 0:
                self._sleep(lw + self._j(1.0))
                f, b = self._load()
        # 수집기 여럿이 동시에 돌아도(매시 작업 + 5분마다 손님 요청) 법원 쪽에서 보면 간격이 지켜지게
        wait = self.gap - (time.time() - float(b.get("last_ts") or 0))
        if wait > 0:
            self._sleep(wait)
            f, b = self._load()
        # 12/13: 1분 몫(두 PC 모두 — 2번 PC 도 하루 · 시간 한도는 없지만 몰아 묻지는 않음)
        lim = MIN_MAX_AFTER_BLOCK if b.get("blocked") else MIN_MAX_ALL
        if uncapped():
            lim = min(lim, DOCS_MIN_MAX)
        pc_max = PC_HOUR_MAX.get(str(pc_no()))
        if pc_max:
            lim = min(lim, pc_max * 3 // 120)
        while b.get("min_k") == f"{now_kst():%H%M}" and int(b.get("min_n") or 0) >= lim:
            self._sleep(61 - now_kst().second + self._j(2.0))
            f, b = self._load()
        mk = f"{now_kst():%H%M}"
        if b.get("min_k") != mk:
            b["min_k"], b["min_n"] = mk, 0
        b["min_n"] = int(b.get("min_n") or 0) + 1
        cap = int(b["cap"])
        free = uncapped()
        if b["count"] >= cap:  # 12/20: 서류 PC 도 하루 한도(10,000 하한)를 넘지 않음 — 12/19 는 한도 없이 돌았음
            raise DailyLimitReached(f"{self.site} 하루 전체 한도 {cap}번")
        hh = f"{now_kst():%H}"
        if pc_max and b["hours"].get(hh, 0) >= pc_max:  # 맡은 일(docs · main)과 상관없이
            raise DailyLimitReached(f"{self.site} {pc_no()}번 PC 이번 시간 {pc_max}번 — 다음 시간에 이어서")
        while not self.hourly and not free and b["hours"].get(hh, 0) >= HOUR_MAX_ALL:
            n = now_kst()
            left = 3600 - n.minute * 60 - n.second + 5
            print(
                f"   {self.site} 이번 시간 {HOUR_MAX_ALL}번 다 씀 — {left // 60}분 쉬고 이어서",
                flush=True,
            )
            self._sleep(left)
            f, b = self._load()
            hh = f"{now_kst():%H}"
        if free and b["hours"].get(hh, 0) >= DOCS_HOUR_MAX:
            raise DailyLimitReached(f"{self.site} 서류 PC 이번 시간 {DOCS_HOUR_MAX}번 — 다음 시간에 이어서")
        if self.hourly and not free and b["hours"].get(hh, 0) >= hour_share(cap):
            raise DailyLimitReached(
                f"{self.site} 이번 시간 몫 {hour_share(cap)}번 — 다음 시간에 이어서"
            )
        b["count"] += 1
        b["hours"][hh] = b["hours"].get(hh, 0) + 1
        by = b.setdefault("by", {})  # 11/23: 단계별 요청 수(날마다 history 에 남음)
        by[STEP] = by.get(STEP, 0) + 1
        kinds = b.setdefault("kinds", {})  # 12/14: 그날 갈래별(목록 · 물건상세 · 서류 · 감정평가서)
        kinds[kind] = kinds.get(kind, 0) + 1
        mins = b.setdefault("mins", {})  # 12/14: 1분마다 단계 · 갈래별 — 최근 MIN_KEEP 분
        mm = mins.setdefault(f"{now_kst():%H:%M}", {})
        sk = f"{STEP} | {kind}"
        mm[sk] = mm.get(sk, 0) + 1
        for k in sorted(mins)[:-MIN_KEEP]:
            mins.pop(k, None)
        if kind == "목록":
            b["list_ts"], b["list_court"] = time.time(), court
        b["pc"] = f"{pc_no()}번 PC"
        b["last_ts"] = time.time()
        _save(f, b)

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
            blocked_msg = any(m in msg for m in BLOCK_MSG)  # 12/13: 막힘 답이 status 200 으로 와 ok 로 보일 수 있음
            if res.get("ok") and not blocked_msg:
                return res
            if blocked_msg or "비정상" in msg:  # 「비정상 IP」 — 다시 시도하지 않고 바로 멈춤
                break
            self._sleep(3.0 * (attempt + 1))
        if self.site:
            msg = str(res.get("msg") or "")
            why = "법원 차단 답" if any(m in msg for m in BLOCK_MSG) or "비정상" in msg else f"응답 이상 {RETRIES}번"
            record_block(self.site, why, what, res.get("status"), msg or str(res)[:600], {"kind": kind})
            day_count = self._shrink()
            LOGS.mkdir(exist_ok=True)
            bf = _block_file(self.site)
            line = f"{now_kst():%Y-%m-%d %H:%M} {what} (그날 {day_count}번째에 막힘)\n"
            if ip := public_ip():  # 12/16: 막힌 때 주소 — 감정평가서가 주소가 바뀌었는지 봄(kapa_pdf.court_blocked_today)
                line += f"ip {ip}\n"
            if bf.exists() and read_until(bf.read_text(encoding="utf-8")) is not None:
                # 오래 막힘 중의 확인도 막힘 → 하루 뒤에 다시 한 번만
                nxt = now_kst() + timedelta(hours=DAILY_CHECK_HOURS)
                line += f"until {nxt:%Y-%m-%d %H:%M}\n"
            bf.write_text(line, encoding="utf-8")
        raise Blocked(
            f"{what}: 응답 이상 (status {res.get('status')}) {str(res.get('msg', ''))[:120]}"
        )

    def between_cases(self) -> None:
        self._sleep(CASE_GAP_SEC + self._j(3.0))
