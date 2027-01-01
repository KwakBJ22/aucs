"""감정평가서 원본 올리기 미룸(12/24 대표님 — 1번 PC 핫스팟 데이터 1.8GB).

휴대폰 핫스팟에 붙어 있으면 PDF 를 Supabase 로 올리지 않고 logs/kapa_upload_queue/ 에 두었다가,
핫스팟이 아닌 인터넷(와이파이)에 붙은 매시 차례 시작 때 올리고 지움. 받기 · DB 기록(작은 것)은 그대로.
올리기는 Supabase 로만 가고 법원 · KAPA 에는 요청을 만들지 않음.
손님 화면의 원본 단추는 core.appraisal_files 줄이 있어야 나오므로, 올리기 전에는 단추가 없음(빈 링크 없음).
"""

import hashlib
import json
import re
import subprocess
import time
from pathlib import Path
from typing import Any

from aucs_workers.collectors.appraisal_folder import upload
from aucs_workers.collectors.polite import pc_no
from aucs_workers.photos import safe_name

# 핫스팟 이름(SSID) 앞부분 목록 — 이 중 하나로 시작하면 핫스팟(대표님 폰은 AndroidHotspot0098). 이름이 다르면 여기에만 더함.
HOTSPOT_SSIDS = ("AndroidHotspot",)
QUEUE = Path(__file__).resolve().parents[4] / "logs" / "kapa_upload_queue"
QUEUE_MAX_MB = 500  # 이보다 쌓이면 관리자 알림
QUEUE_MAX_DAYS = 3  # 이보다 오래 못 올렸으면 관리자 알림
FLUSH_SEC = 600  # 한 번에 올리는 시간(매시 차례를 오래 붙잡지 않게)


def current_ssid() -> str | None:
    """지금 붙은 와이파이 이름(Windows netsh). 못 읽으면 None."""
    try:
        out = subprocess.run(["netsh", "wlan", "show", "interfaces"], capture_output=True, timeout=10,
                             check=False).stdout.decode("utf-8", "replace")  # fmt: skip
    except Exception:  # noqa: BLE001
        return None
    m = re.search(
        r"^\s*SSID\s*:\s*(.+?)\s*$", out, re.M
    )  # 「BSSID」 줄은 SSID 앞에 글자가 있어 맞지 않음
    return m.group(1) if m else None


def is_hotspot(ssid: str | None = None) -> bool:
    """핫스팟이면 True — 못 읽으면 1번 PC 만 True(12/25 대표님 「1번은 늘 핫스팟」), 다른 PC 는 바로 올림."""
    s = ssid if ssid is not None else current_ssid()
    if not s:
        return pc_no() == 1
    return s.startswith(HOTSPOT_SSIDS)


def put(case_id: str, data: dict[str, Any], pdf: bytes) -> Path:
    """올리기를 미룸 — PDF 와 올릴 때 필요한 작은 기록을 큐에 둠."""
    QUEUE.mkdir(parents=True, exist_ok=True)
    stem = f"{safe_name(case_id)}_{hashlib.sha1(case_id.encode()).hexdigest()[:8]}"  # 한글은 safe_name 이 지워 이름이 겹칠 수 있어 해시를 붙임
    (QUEUE / f"{stem}.json").write_text(
        json.dumps({"case_id": case_id, "data": data}, ensure_ascii=False), encoding="utf-8"
    )
    p = QUEUE / f"{stem}.pdf"
    p.write_bytes(pdf)
    return p


def size_mb() -> float:
    return sum(f.stat().st_size for f in QUEUE.glob("*.pdf")) / 1048576 if QUEUE.exists() else 0.0


def flush(conn: Any, now: float | None = None) -> tuple[int, int]:
    """핫스팟이 아니면 큐의 PDF 를 올리고 지움. (올린 건수, 올린 바이트)."""
    if not QUEUE.exists() or is_hotspot():
        return 0, 0
    t0, n, nbytes = time.time() if now is None else now, 0, 0
    for meta in sorted(QUEUE.glob("*.json")):
        if time.time() - t0 > FLUSH_SEC:
            break
        pdf = meta.with_suffix(".pdf")
        try:
            rec = json.loads(meta.read_text(encoding="utf-8"))
            raw = pdf.read_bytes()
            upload(conn, rec["case_id"], rec["data"], raw)
            done = conn.execute(
                "select 1 from core.appraisal_files where case_id = %s", (rec["case_id"],)
            ).fetchone()
        except Exception as e:  # noqa: BLE001 — 못 올리면 큐에 그대로 두고 다음 차례에
            print(f"   [올리기 큐] {meta.stem} 못 올림({type(e).__name__})", flush=True)
            continue
        if done:
            meta.unlink(missing_ok=True)
            pdf.unlink(missing_ok=True)
            n += 1
            nbytes += len(raw)
    return n, nbytes


def alert_text() -> str | None:
    """큐가 500MB 넘거나 사흘 넘게 안 올라갔으면 알릴 글."""
    files = list(QUEUE.glob("*.pdf")) if QUEUE.exists() else []
    if not files:
        return None
    mb, oldest = size_mb(), min(f.stat().st_mtime for f in files)
    days = (time.time() - oldest) / 86400
    if mb > QUEUE_MAX_MB or days > QUEUE_MAX_DAYS:
        return f"감정평가서 올리기 큐 {len(files)}건 · {mb:.0f}MB · 가장 오래된 것 {days:.1f}일 — 와이파이에 붙으면 올라가요"
    return None


def turn_start(conn: Any) -> None:
    """매시 차례 시작 때 — 큐를 올리고, 쌓였으면 관리자 알림. 실패해도 차례는 계속."""
    try:
        n, b = flush(conn)
        if n:
            print(f"   감정평가서 큐 {n}건 올림({b / 1048576:.1f}MB)", flush=True)
        text = alert_text()
        if text:
            from aucs_workers.jobs.notify import send_pushes
            from aucs_workers.ops_watch import tell_admins

            if tell_admins(conn, "kapa_queue", text):
                conn.commit()
                send_pushes(conn)
            conn.commit()
    except Exception as e:  # noqa: BLE001
        print(f"   [올리기 큐] 확인 못 함({type(e).__name__})", flush=True)


def flush_if_any() -> None:
    """큐에 있으면 올림(없으면 DB 도 안 엶) — 매시 차례의 쉼 판단(pc_settings.gate)보다 먼저. Supabase 로만, 법원 요청 없음."""
    if not QUEUE.exists() or not any(QUEUE.glob("*.pdf")):
        return
    try:
        from aucs_workers.db import connect

        with connect() as conn:
            turn_start(conn)
    except Exception as e:  # noqa: BLE001
        print(f"   [올리기 큐] 못 함({type(e).__name__})", flush=True)
