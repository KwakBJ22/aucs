"""매각물건명세서 원본(법원 문서뷰어 streamdocs 의 쪽별 글) → 임차인 줄(11/26 지시 1126a).

뷰어는 쪽마다 /streamdocs/v4/documents/<id>/texts/<쪽> 로 글 조각(text + 글자마다 rect)을 줌.
그림 PDF 가 아니라 글이라 자리(x · y)로 표를 다시 짬:
  점유자 성명 | 점유부분 | 정보출처 구분 | 점유의 권원 | 임대차기간 | 보증금 | 차임 | 전입신고일자 | 확정일자 | 배당요구여부(일자)
- 한 칸 글이 위아래로 여러 줄(이름 「한국주/택금융/공사」, 기간 「2020.04.02.~/2022.04.02」)이고 가운데 줄에 나머지 칸이 있음
  → 보증금 · 차임 · 배당요구 · 출처가 있는 줄을 「본 줄」로 잡고, 다른 줄은 가까운 본 줄에 붙임.
  이름 칸은 본 줄 사이 가장 넓은 틈에서 나눔(위아래 가운데 맞춤이라 가까운 본 줄로 붙이면 틀림).
- 같은 사람이 출처만 달리 두 줄(등기사항전부증명서 · 권리신고)이면 하나로 합침 — 보증금을 두 번 세지 않게.
"""

import re
from datetime import date
from typing import Any

from aucs_workers.extract.case_docs import parse_dot_date, parse_krw

Word = tuple[int, float, float, float, str]  # 쪽, 위(y — 클수록 위), 왼쪽, 오른쪽, 글

# 머리 칸 왼쪽(11/26 서울동부 · 중앙 · 남부 세 건 — 법원 양식이 같음). 머리를 찾으면 그 자리로 고침
COLS = [
    ("name", 0), ("part", 62), ("source", 108), ("title", 160), ("period", 192),
    ("deposit", 262), ("rent", 318), ("move_in", 378), ("fixed", 440), ("claim", 497),
]  # fmt: skip
MONEY = re.compile(r"^\d{1,3}(,\d{3})+$|^\d+$")
# 앞에 숫자가 붙은 것은 날짜로 안 읽음 — 12/20 법원 원문 오타 「20202.09.14.」를 0202년으로 읽었음(서울중앙 2026타경101330)
DATE = re.compile(r"(?<!\d)\d{4}\.\d{1,2}\.\d{1,2}")
# 빗금(「2015/01/21.」) · 「2016년2월25일」 → 점 날짜로 바꿔 한 번 더 읽는 데 씀(1/1)
OTHER_DATE = re.compile(r"(?<!\d)(\d{4})\s*[/년]\s*(\d{1,2})\s*[/월]\s*(\d{1,2})일?\.?")
DATE_KEYS = ("move_in_date", "fixed_date", "claim_date")
HEAD_WORDS = {"성", "명", "부분", "구", "분", "권", "원", "(점유기간)", "보", "증", "금", "차", "임", "록", "신청일자", "배당",
              "(배당요구일자)", "확정일자", "요구여부"}  # fmt: skip
SOURCES = ("현황조사", "권리신고", "등기사항", "임차권", "부증명서", "전입세대", "주민등록")


def words_from_texts(pages: dict[int, list[dict[str, Any]]]) -> list[Word]:
    """쪽별 글 조각 → 낱말(빈칸 또는 6pt 넘는 틈에서 끊음). 글자 수와 rect 수가 다르면 조각을 비율로 나눔."""
    out: list[Word] = []
    for p in sorted(pages):
        for s in pages[p] or []:
            text, rects = str(s.get("text") or ""), s.get("rect") or []
            if not text.strip() or not rects:
                continue
            if len(rects) != len(text):
                x0, x1 = float(rects[0]["left"]), float(rects[-1]["right"])
                step = (x1 - x0) / max(1, len(text))
                rects = [
                    {"left": x0 + i * step, "right": x0 + (i + 1) * step, "top": rects[0]["top"]}
                    for i in range(len(text))
                ]
            cur, cx0, cx1, cy = "", 0.0, 0.0, 0.0
            for ch, r in zip(text, rects, strict=False):
                gap = cur and float(r["left"]) - cx1 > 6
                if ch.isspace() or gap:
                    if cur:
                        out.append((p, cy, cx0, cx1, cur))
                    cur = ""
                    if ch.isspace():
                        continue
                if not cur:
                    cx0, cy = float(r["left"]), float(r["top"])
                cur, cx1 = cur + ch, float(r["right"])
            if cur:
                out.append((p, cy, cx0, cx1, cur))
    return out


def _lines(ws: list[Word]) -> list[list[Word]]:
    """같은 쪽 · 같은 높이(2pt 안) 낱말 → 줄(위에서 아래로)."""
    ws = sorted(ws, key=lambda w: (w[0], -w[1], w[2]))
    out: list[list[Word]] = []
    for w in ws:
        if out and out[-1][0][0] == w[0] and abs(out[-1][0][1] - w[1]) <= 2:
            out[-1].append(w)
        else:
            out.append([w])
    return out


def _col(x: float, cols: list[tuple[str, float]]) -> str:
    name = cols[0][0]
    for n, left in cols:
        if x >= left:
            name = n
    return name


def _header_cols(
    lines: list[list[Word]], shifted: bool = False, movein: bool = False
) -> list[tuple[str, float]]:
    """머리 줄(「성 명 · 부분 · 구 분 · 권 원 · (점유기간)」 · 「보 증 금 차 임 … 확정일자 요구여부」)에서 칸 왼쪽을 고침 — 못 찾으면 기본값.

    12/20: 앞 칸이 오른쪽으로 밀린 양식(서울북부 2025타경5735 — 성명 63 · 부분 131)이 있어 앞 다섯 칸도 머리에서 읽음.
    빼는 값은 기본 양식(성명 36 · 부분 78 · 구 120 · 권 169 · (점유기간) 212)에서 기본값이 그대로 나오게 맞춤.
    """
    cols: dict[str, float] = dict(COLS)
    for ln in lines:
        t = {w[4]: w for w in ln}
        # 다시 읽기(shifted)에서만, 성명 머리가 오른쪽(55 넘게)으로 밀린 양식만 — 다른 양식은 기본값이 더 잘 맞음
        #   (12/20 저장된 명세서 1,892장으로 견줌: 늘 쓰면 잘 읽던 9장이 나빠짐)
        if shifted and "부분" in t and "권" in t and "성" in t and t["성"][2] >= 55:
            cols["part"] = t["부분"][2] - 16
            if "구" in t:
                cols["source"] = t["구"][2] - 12
            cols["title"] = t["권"][2] - 9
            if "(점유기간)" in t:
                cols["period"] = t["(점유기간)"][2] - 20
            break
    for ln in lines:
        t = {w[4]: w for w in ln}
        if "확정일자" in t and "요구여부" in t:
            cols["fixed"] = t["확정일자"][2] - 12
            cols["claim"] = t["요구여부"][2] - 22
            if "보" in t:
                cols["deposit"] = t["보"][2] - 10
            if "차" in t:
                cols["rent"] = t["차"][2] - 25
            break
    if movein:  # 전입 칸도 머리에서(1/1) — 기본 양식(머리 384 · 날짜 389)보다 왼쪽일 때만 당김
        head = next((w[2] for ln in lines for w in ln if w[4].startswith("전입신고일") and 300 < w[2] < 440), None)  # fmt: skip
        if head is not None and head - 6 < cols["move_in"] - 1:
            cols["move_in"] = head - 6
    return sorted(cols.items(), key=lambda c: c[1])


def _is_main(ln: list[Word], cols: list[tuple[str, float]], loose: bool = False) -> bool:
    for w in ln:
        c = _col((w[2] + min(w[3], w[2] + 40)) / 2, cols)
        if c in ("deposit", "rent") and MONEY.match(w[4]):
            return True
        if c == "claim":
            return True
        if c == "source" and any(w[4].startswith(s) for s in ("현황조사", "권리신고")):
            return True
        # 12/20 다시 읽기(loose)에서만: 출처 칸 글자가 「현황 / 조사」 · 「현 / 황 / 조 / 사」로 끊긴 양식
        #   (평택 2025타경72629 · 안산 2026타경50044) — 늘 쓰면 잘 읽던 55장의 이름이 갈라짐
        if loose and c == "source" and w[4] in ("현황", "현"):
            return True
    return False


def _join(parts: list[str]) -> str:
    out = ""
    for s in parts:
        if out and re.match(r"[가-힣(:)㈜]", s[:1]) and re.search(r"[가-힣(:)㈜]$", out):
            out += s
        else:
            out += (" " if out else "") + s
    return out


def _money(parts: list[str]) -> int | None:
    """금액 칸 조각 → 원. 같은 사람 두 줄(등기 · 권리신고)이 한 칸에 모이면 「250,000,000」 둘이 이어 붙어
    25경 원이 됐음(11/27 서울북부 2025타경11716) → 금액을 하나씩 읽고 첫 금액을 씀."""
    vals = [v for p in parts if (v := parse_krw(p))]
    if not vals:
        joined = "".join(parts)  # 「250,」 / 「000,000」 처럼 한 금액이 갈라진 때만
        return parse_krw(joined) if joined else None
    return vals[0]


def _join_dates(parts: list[str]) -> str:
    """날짜 칸 조각 잇기 — 줄이 바뀌며 「2022.08.1 / 0.」처럼 나뉜 날짜를 붙임(11/27 성남 2025타경52870: 08-10 을 08-01 로 읽었음)."""
    out = ""
    for s in parts:
        if out and s[:1].isdigit() and (out[-1].isdigit() or out[-1] == "."):
            out += s
        else:
            out += (" " if out else "") + s
    return out


def table_words(ws: list[Word]) -> tuple[list[Word], bool]:
    """임차인 표 칸 안 낱말만(머리 아래 ~ 「<비고>」 위, 쪽을 넘으면 이어서). (낱말, 「조사된 임차내역없음」)"""
    out: list[Word] = []
    none = False
    on = False
    for ln in _lines(ws):
        text = " ".join(w[4] for w in ln)
        if "임차내역없음" in text.replace(" ", ""):
            none = True
        # 머리 끝 줄 「록 신청일자」 — 12/20: 그 줄 없이 「(배당요구일자)」로 끝나는 양식도 있음(안산 2024타경71202)
        #   「(배당요구일 / 자)」로 끊긴 양식도(인천 2026타경100942)
        if (re.search(r"신청일자(\s*자\))?$", text) or text.endswith("(배당요구일자)")) and ln[0][
            2
        ] > 300:
            on = True
            continue
        if on and all(w[4] in HEAD_WORDS for w in ln):  # 그 뒤 남은 머리 조각
            continue
        if on and (
            text.startswith("<비고>") or text.startswith("※") or text.startswith("등기된 부동산")
        ):
            on = False
            continue
        if on and re.fullmatch(r"\d+\s*/\s*\d+", text):  # 쪽 번호
            continue
        if on:
            out.extend(ln)
    return out, none


def parse_tenants(ws: list[Word]) -> dict[str, Any]:
    """낱말 → 임차인 줄. 빗금 · 년월일로 적힌 날짜는 점 날짜로 바꿔 다시 읽어 빈 날짜 칸만 채움(1/1).

    바꾼 글로 통째로 읽으면 줄 수 · 있던 날짜까지 바뀌어(명세서 16장) 줄과 다른 값은 처음 읽은 그대로 둠.
    """
    res = _read_filled(ws)
    dotted = _dotted(ws)
    if dotted != ws and any(r[k] is None for r in res["rows"] for k in DATE_KEYS):
        _fill_dates(res["rows"], _read_filled(dotted)["rows"])
    return res


def _dotted(ws: list[Word]) -> list[Word]:
    """빗금 · 년월일 날짜를 점 날짜로 바꾼 낱말."""
    return [(*w[:4], OTHER_DATE.sub(r"\1.\2.\3.", w[4]), *w[5:]) for w in ws]


def _fill_dates(rows: list[dict[str, Any]], other: list[dict[str, Any]]) -> None:
    """같은 자리(줄 수가 같을 때) 또는 같은 이름 줄에서 날짜가 하나로 정해질 때만 빈 칸을 채움."""
    for i, r in enumerate(rows):
        who = (r.get("name"), r["deposit_krw"])
        if len(other) == len(rows) and (other[i].get("name"), other[i]["deposit_krw"]) == who:
            cand = [other[i]]
        else:
            cand = [o for o in other if r.get("name") and o.get("name") == r["name"]]
            if r["deposit_krw"] is not None:
                cand = [o for o in cand if o["deposit_krw"] in (r["deposit_krw"], None)]
        for k in DATE_KEYS:
            dates = {o[k] for o in cand if o[k]}
            if r[k] is None and len(dates) == 1:
                r[k] = dates.pop()


def _read_filled(ws: list[Word]) -> dict[str, Any]:
    """낱말 → 임차인 줄. 읽은 뒤 전입일이 빈 줄만, 전입 칸을 머리 자리에 맞춰 다시 읽은 값으로 채움(1/1).

    서울중앙 양식은 머리 370 · 날짜 374 라 기본값 378 이면 날짜가 차임 칸으로 들어가 전입일이 사라졌음. 칸을 옮겨
    통째로 다시 읽으면 줄 합치기 판단까지 바뀌어(명세서 21장의 줄 수) 빈 전입일만 채움 — 이름 · 보증금 · 줄은 그대로.
    """
    res = _read(ws)
    if any(r["move_in_date"] is None for r in res["rows"]):
        _fill_move_in(res["rows"], _read(ws, movein=True)["rows"])
    return res


def _fill_move_in(rows: list[dict[str, Any]], other: list[dict[str, Any]]) -> None:
    """같은 이름(보증금이 있으면 같은 보증금)의 전입일이 하나로 정해질 때만 채움."""
    for r in rows:
        if r["move_in_date"] or not r.get("name"):
            continue
        cand = [o for o in other if o.get("name") == r["name"] and o["move_in_date"]]
        if r["deposit_krw"] is not None:
            cand = [o for o in cand if o["deposit_krw"] in (r["deposit_krw"], None)]
        dates = {o["move_in_date"] for o in cand}
        if len(dates) == 1:
            r["move_in_date"] = dates.pop()


def movein_dates(ws: list[Word]) -> set[Any]:
    """표의 전입 칸에 적힌 날짜 전부(줄 나누기와 무관) — 자료 점검이 임차인 줄에서 빠진 전입일을 셈."""
    tws, _ = table_words(ws)
    cols = _header_cols(_lines(ws), movein=True)
    found = (
        m for w in _dotted(tws) if _col(w[2] + 1, cols) == "move_in" for m in DATE.findall(w[4])
    )
    return {d for m in found if (d := parse_dot_date(m))}


def _read(ws: list[Word], movein: bool = False) -> dict[str, Any]:
    """낱말 → {"none": 임차내역 없음, "rows": [임차인 줄]}.

    12/20: 한 줄도 못 읽었고 「임차내역 없음」도 아니면, 칸이 밀린 양식 · 끊긴 출처 글자로 한 번 더 읽음
    (진행 사건 17건이 현황조사서엔 임차인이 있는데 명세서에서 못 읽어 0명이었음). 잘 읽던 것은 그대로.
    """
    res = _parse_tenants(ws, retry=False, movein=movein)
    if res["rows"] or res["none"]:
        return res
    again = _parse_tenants(ws, retry=True, movein=movein)
    return again if again["rows"] else res


def _parse_tenants(ws: list[Word], retry: bool, movein: bool) -> dict[str, Any]:
    tws, none = table_words(ws)
    all_lines = _lines(ws)
    cols = _header_cols(all_lines, shifted=retry, movein=movein)
    lines = _lines(tws)
    mains = [i for i, ln in enumerate(lines) if _is_main(ln, cols, loose=retry)]
    if not mains:
        return {"none": none, "rows": []}
    recs: list[dict[str, list[str]]] = [{} for _ in mains]
    name_at: list[list[tuple[int, float]]] = [[] for _ in mains]  # 이름 낱말의 (쪽, y)

    def put(r: int, w: Word) -> None:
        c = _col(w[2] + 1, cols)
        recs[r].setdefault(c, []).append(w[4])
        if c == "name":
            name_at[r].append((w[0], w[1]))

    # 본 줄 사이를 가장 넓은 틈에서 나눔 → 줄 i 가 몇 번째 본 줄 몫인지
    owner = [0] * len(lines)
    for k, m in enumerate(mains):
        lo = mains[k - 1] + 1 if k else 0
        if k:
            prev_m = mains[k - 1]
            gaps = [
                (
                    lines[j][0][1] - lines[j + 1][0][1]
                    if lines[j][0][0] == lines[j + 1][0][0]
                    else 99,
                    j,
                )
                for j in range(prev_m, m)
            ]
            cut = max(gaps)[1]  # cut 줄까지 앞 본 줄, 그다음부터 이 본 줄
            for j in range(lo, m + 1):
                owner[j] = k - 1 if j <= cut else k
        else:
            for j in range(0, m + 1):
                owner[j] = 0
    for j in range(mains[-1] + 1, len(lines)):
        owner[j] = len(mains) - 1
    for j, ln in enumerate(lines):
        for w in ln:
            c = _col(w[2] + 1, cols)
            if c == "name" or j in mains:
                put(owner[j], w)
            else:  # 다른 칸은 가까운 본 줄(위아래 한두 줄)
                near = min(
                    range(len(mains)),
                    key=lambda k: (
                        abs(lines[mains[k]][0][1] - w[1]) if lines[mains[k]][0][0] == w[0] else 999,
                        k,
                    ),
                )
                put(near, w)
    rows: list[dict[str, Any]] = []
    for k_rec, r in enumerate(recs):
        name = _join(r.get("name", []))
        dates_in = DATE.findall(_join_dates(r.get("move_in", [])))
        dates_fx = DATE.findall(_join_dates(r.get("fixed", [])))
        claim_t = _join_dates(r.get("claim", []))
        row = {
            "name": name or None,
            "part": " ".join(r.get("part", [])) or None,
            "source": _join(r.get("source", [])) or None,
            "title": _join(r.get("title", [])) or None,
            "period": "".join(r.get("period", [])) or None,
            "deposit_krw": _money(r.get("deposit", [])),
            "monthly_rent_krw": _money(r.get("rent", [])),
            "move_in_date": parse_dot_date(dates_in[0]) if dates_in else None,
            "fixed_date": parse_dot_date(dates_fx[0]) if dates_fx else None,
            "claim_date": parse_dot_date(claim_t),
            "claim_text": claim_t or None,
            "_k": k_rec,
        }
        if not row["name"]:
            prev: dict[str, Any] = rows[-1] if rows else {}
            # 한 사람 칸이 두 본 줄로 잡힌 경우(출처 줄 · 금액 줄이 따로) — 서로 비는 칸만 채우면 합침
            if (
                prev
                and not row["source"]
                and not row["part"]
                and all(
                    prev.get(k) is None or row.get(k) is None or prev[k] == row[k]
                    for k in (
                        "deposit_krw",
                        "monthly_rent_krw",
                        "move_in_date",
                        "fixed_date",
                        "claim_date",
                    )
                )
            ):
                for key, v in row.items():
                    if v is not None and prev.get(key) is None:
                        prev[key] = v
                    elif key in ("title", "period") and v and prev.get(key) and v not in prev[key]:
                        prev[key] = prev[key] + v
                continue
            row["name_shared"] = (
                True  # 이름 칸이 여러 줄을 한 칸으로 묶은 경우 — 이름은 아래 _borrow_names 가 정함
            )
        rows.append(row)
    # 본 줄 자리(쪽, y) · 이름 자리(쪽, 가운데 y) — 이름 없는 줄은 자리가 가까운 같은 임대차 이름을 씀
    at = [(lines[m][0][0], lines[m][0][1]) for m in mains]
    nm_at = [(a[0][0], sum(y for _, y in a) / len(a)) if a else None for a in name_at]
    _borrow_names(rows, [at[r["_k"]] for r in rows], [nm_at[r["_k"]] for r in rows])
    # 한 이름이 여러 줄로 두 본 줄에 걸쳐 갈라진 것(「주식회 / 사 / 에이치 | 와이디 / 자인」, 서울북부 2026타경50142):
    # 앞 칸 마지막 이름 줄과 뒤 칸 첫 이름 줄이 칸 안 줄 간격만큼 붙어 있고 두 줄이 같은 임대차(전입 · 보증금 같고
    # 다른 값 없음)일 때만 한 이름. 외국인 두 사람 이름이 붙어 있어도 전입이 달라 잇지 않음(서울동부 2025타경51836)
    for a, b in zip(rows, rows[1:], strict=False):
        ka, kb = a["_k"], b["_k"]
        na, nb = name_at[ka], name_at[kb]
        if (kb == ka + 1 and na and nb and na[-1][0] == nb[0][0] and 0 < na[-1][1] - nb[0][1] <= NAME_LINE_GAP
                and a.get("name") != b.get("name") and _same_tenancy(a, b) >= 1
                # 보증기관 줄과 원래 임차인 줄은 이름이 붙어 있어도 따로(뒤 fix_names · merge_same 이 한 사람으로)
                # — 11/30 처음 판이 「주택도시보증공사(임차인:최유지)최유지」로 이어 두 줄 다 남겼음(인천 2023타경12366)
                and not _GUAR_NAME.search((a.get("name") or "") + (b.get("name") or ""))):  # fmt: skip
            a["name"] = b["name"] = _join(recs[ka].get("name", []) + recs[kb].get("name", []))
    for r in rows:
        r.pop("_k", None)
    return {"none": none and not rows, "rows": merge_same(fix_names(merge_fragments(rows)))}


_GUAR_NAME = re.compile(r"보증|주택금융|주택도|토지주택|은행|임차인")
NAME_LINE_GAP = 15  # 한 칸 안 줄 간격(약 13) — 이보다 가까우면 같은 이름 칸


def _same_tenancy(a: dict[str, Any], b: dict[str, Any]) -> int:
    """두 줄이 같은 임대차로 보이는 정도 — 서로 다른 값이 있으면 -1, 아니면 같은 값 수(「미상」 호는 셈하지 않음)."""
    n = 0
    for k in ("move_in_date", "deposit_krw", "fixed_date", "part"):
        x, y = a.get(k), b.get(k)
        if k == "part" and "미상" in (x, y):
            continue
        if x is None or y is None:
            continue
        if x != y:
            return -1
        n += 1
    return n


def _borrow_names(
    rows: list[dict[str, Any]],
    at: list[tuple[int, float]] | None = None,
    name_at: list[tuple[int, float] | None] | None = None,
) -> None:
    """이름 없는 줄(이름 칸이 여러 줄을 한 칸으로 묶음)의 이름을 앞 · 뒤 줄에서 가져옴.

    이름은 칸 가운데(보통 현황조사 줄)에 있어 위 줄(등기사항)은 뒤 사람, 아래 줄(권리신고)은 앞 사람 몫.
    예전엔 늘 앞 사람 이름을 써서 다음 사람의 등기 줄이 앞 사람 것이 됐음(서울남부 2024타경6257 — 김민수 202호 1억,
    한 사람을 두 번 셈). 서로 다른 값이 없는 줄 가운데 같은 값이 많은 쪽 → 이름 자리가 가까운 쪽. 아무것도 없으면 앞 사람."""
    named = [r.get("name") for r in rows]

    def dist(i: int, j: int) -> float:
        if not at or not name_at or name_at[j] is None or at[i][0] != name_at[j][0]:  # type: ignore[index]
            return 999.0
        gap: float = abs(at[i][1] - name_at[j][1])  # type: ignore[index]
        return gap

    for i, r in enumerate(rows):
        if named[i] or not r.get("name_shared"):
            continue
        cands = [
            (sc, -dist(i, j), j)
            for j in (i - 1, i + 1, i - 2, i + 2)
            if 0 <= j < len(rows) and named[j] and (sc := _same_tenancy(r, rows[j])) >= 0
        ]
        if cands:
            r["name"] = named[max(cands)[2]]
        elif i and named[i - 1]:
            r["name"] = named[i - 1]


GUARANTORS = ("주택도시보증공사", "한국주택금융공사", "서울보증보험", "한국토지주택공사")
_HEIR_IN_NAME = re.compile(r"^(.+?)(?:" + "|".join(GUARANTORS) + r")\((?:임차인\s*:?\s*)?\1\)$")


_KEYS = ("deposit_krw", "move_in_date", "fixed_date", "claim_date", "monthly_rent_krw", "part")


def merge_fragments(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """한 사람 칸이 여러 줄로 쪼개진 것(이름 · 호 · 출처 중 빈 칸이 있는 줄)을 바로 옆 줄과 합침(11/27).

    서울동부 2025타경52605: 박수연 한 사람이 「(이름 없음) 601호 등기 2.1억」 · 「박수연 2.1억」 · 「박수연 601호
    권리신고」 세 줄로 나왔음. 서로 다른 값이 하나도 없고, 같은 값이 하나 이상이고, 둘 중 하나가 덜 찬 줄일 때만 합침."""
    out: list[dict[str, Any]] = []
    for r in rows:
        prev = out[-1] if out else None
        if prev is not None:

            def part(x: dict[str, Any]) -> bool:
                return not (x.get("name") and x.get("part") and x.get("source"))

            clash = any(
                prev.get(k) is not None and r.get(k) is not None and prev[k] != r[k] for k in _KEYS
            )
            same = any(
                prev.get(k) is not None and prev.get(k) == r.get(k) for k in (*_KEYS, "name")
            )
            names_ok = (
                not (prev.get("name") and r.get("name"))
                or prev["name"] == r["name"]
                or part(r)
                or part(prev)
            )
            if not clash and same and names_ok and (part(prev) or part(r)):
                for k, v in r.items():
                    if v is None:
                        continue
                    if k == "name" and prev.get("name") and prev["name"] != v:
                        prev["name"] = _join([prev["name"], v])
                    elif k == "source" and prev.get("source") and v not in prev["source"]:
                        prev["source"] = prev["source"] + " · " + v
                    elif prev.get(k) is None:
                        prev[k] = v
                continue
        out.append(dict(r))
    return out


def fix_names(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """이름 칸이 줄을 넘어 앞뒤 사람에게 갈라 붙은 것을 바로잡음(11/27 — 진행 명세서 원본 524줄 중 109줄).

    ① 「유현성한국주택금융」 + 「공사(임차인:유현성)」 → 「유현성」 + 「한국주택금융공사(임차인:유현성)」
    ② 이름이 빈 줄은 보증금 · 전입일이 같은 다른 줄의 이름으로(같은 사람이 출처만 다른 줄 — 서울… 2025타경508836)."""
    rows = [dict(r) for r in rows]
    for i in range(len(rows) - 1):
        a, b = rows[i].get("name") or "", rows[i + 1].get("name") or ""
        for g in GUARANTORS:
            # 11/30: 앞 줄에 기관 이름이 이미 있어도 끝에 조각이 붙었으면 뗌(「주택도시보증공사주택도」 + 「시보증공사(박성희)」,
            # 서울북부 2025타경52151)
            if b.startswith(g):
                continue
            for k in range(len(g) - 1, 0, -1):
                if a.endswith(g[:k]) and b.startswith(g[k:]):
                    rows[i]["name"] = a[:-k] or None
                    rows[i + 1]["name"] = g + b[len(g) - k :]
                    break
            else:
                continue
            break
    for i in range(len(rows) - 1):
        # 11/30: 「주택도시보증공사(임차인:」 + 「최유지)최유지」 — 괄호 안 조각은 앞 줄 몫(인천 2023타경12366)
        a, b = rows[i].get("name") or "", rows[i + 1].get("name") or ""
        if a.count("(") > a.count(")") and ")" in b:
            k = b.index(")") + 1
            rows[i]["name"], rows[i + 1]["name"] = a + b[:k], b[k:] or None
    for r in rows:
        # 「박종민주택도시보증공사(박종민)」 — 두 줄이 한 칸에 모인 것: 원래 임차인 이름만(보증기관은 셈에서 한 사람)
        nm = r.get("name") or ""
        if m := _HEIR_IN_NAME.match(nm):
            r["name"] = m.group(1)
    for r in rows:
        if r.get("name") or not (r.get("deposit_krw") or r.get("move_in_date")):
            continue
        twin = next(
            (o for o in rows if o is not r and o.get("name")
             and o.get("deposit_krw") == r.get("deposit_krw") and o.get("move_in_date") == r.get("move_in_date")),
            None,
        )  # fmt: skip
        if twin:
            r["name"] = twin["name"]
    return rows


def _heir_of(name: str | None) -> str | None:
    m = re.search(r"\(임차인\s*:?\s*([^)]+)\)", name or "")
    return m.group(1).strip() if m else None


def merge_same(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """같은 사람 · 같은 보증금 · 같은 전입일 → 한 줄(출처는 합치고 배당요구 날짜는 있는 것)."""
    out: list[dict[str, Any]] = []
    for r in rows:
        # 「한국주택금융공사(임차인:김은)」처럼 임차인 권리를 이어받은 줄 → 그 임차인과 같은 보증금이면 한 줄(11/26 서울동부 2025타경51836)
        heir = re.search(r"\(임차인\s*:?\s*([^)]+)\)", r["name"] or "")
        who = heir.group(1).strip() if heir else r["name"]
        twin = next(
            (o for o in out if o["name"] == who
             and ((
                 (o["deposit_krw"] == r["deposit_krw"]
                  # 11/27: 현황조사 줄(보증금 「미상」)과 권리신고 줄 — 같은 이름 · 같은 전입이면 한 사람
                  or (not heir and None in (o["deposit_krw"], r["deposit_krw"]) and o["move_in_date"] is not None))
                 and (heir or o["move_in_date"] == r["move_in_date"]
                      # 11/30: 등기 줄(전세권 — 전입 없음)과 권리신고 줄, 같은 이름 · 같은 보증금(수원 2025타경52939)
                      or (o["deposit_krw"] is not None and o["deposit_krw"] == r["deposit_krw"]
                          and None in (o["move_in_date"], r["move_in_date"]))))
                 # 11/30: 같은 이름 · 같은 호 · 서로 다른 값 없음(상가 법인 — 전입 · 확정 없음, 서울동부 2025타경51813)
                 or (not heir and _same_tenancy(o, r) >= 1 and o.get("part") not in (None, "미상")
                     and o.get("part") == r.get("part")))),
            None,
        )  # fmt: skip
        if twin is None and not heir and r["deposit_krw"] is not None:
            # 11/30: 보증기관(임차인:X) 줄이 먼저, X 줄이 뒤에 온 경우(인천 2023타경12366) — 같은 보증금이면 한 사람
            twin = next((o for o in out if _heir_of(o["name"]) == r["name"]
                         and o["deposit_krw"] == r["deposit_krw"]), None)  # fmt: skip
            if twin is not None:
                twin["heir"], twin["name"] = twin["name"], r["name"]
        if not twin:
            out.append(dict(r))
            continue
        twin["source"] = " · ".join(x for x in (twin["source"], r["source"]) if x)
        if heir:
            twin["heir"] = r["name"]
        if twin["move_in_date"] is None and r["move_in_date"] is not None:
            # 1/1: 앞 줄(등기)은 비고 뒤 줄(권리신고)에만 있는 전입일 — 합치는 판단이 바뀌지 않게 끝에 옮김
            twin.setdefault("_move_in", r["move_in_date"])
        for k in ("claim_date", "fixed_date", "monthly_rent_krw", "part", "period", "deposit_krw"):
            if twin.get(k) is None and r.get(k) is not None:
                twin[k] = r[k]
        if twin.get("claim_date") is None and r.get("claim_text"):
            twin["claim_text"] = r["claim_text"]
    for o in out:
        if "_move_in" in o:
            o["move_in_date"] = o["move_in_date"] or o.pop("_move_in")
    return out


def first_date(text: str | None) -> date | None:
    return parse_dot_date(text)
