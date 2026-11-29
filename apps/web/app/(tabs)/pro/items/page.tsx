"use client";

import { useFresh } from "@/lib/api/fresh";
import { Delayed, Sk } from "@/components/skeleton";
import { PageHeader } from "@/components/layout/page-header";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";
import { fetchRegions, type RegionRow } from "@/lib/api/items";
import {
  fetchPro,
  fromQuery,
  downloadProCsv,
  toQuery,
  type ProFilter,
  type ProResult,
  type ProRow,
} from "@/lib/api/pro";
import { copy } from "@/lib/copy.ko";
import { PickPanel } from "@/components/pick-panel";
import { useIsPc } from "@/lib/use-pc";
import { dday, won } from "@/lib/format";
import { DDay } from "@/components/dday";

const t = copy.pro;
type ColKey = keyof typeof t.cols;
const ALL_COLS = Object.keys(t.cols) as ColKey[];
const DEFAULT_COLS: ColKey[] = [
  "case",
  "usage",
  "address",
  "area",
  "appraisal",
  "min",
  "failed",
  "date",
  "market",
  "signal",
];
const COLS_KEY = "aucs.pro.cols";

function cell(r: ProRow, k: ColKey): React.ReactNode {
  switch (k) {
    case "case":
      return (
        <Link
          prefetch={false}
          href={`/item/${encodeURIComponent(r.item_id)}`}
          style={r.source === "onbid" ? { color: "var(--blue-text)" } : undefined}
        >
          {r.court} {r.case_no}
          {r.item_no > 1 ? `-${r.item_no}` : ""}
        </Link>
      );
    case "usage":
      return r.usage;
    case "address": // 시·도는 빼고 두 줄까지(전체는 마우스를 올리면)
      return (
        <span className="clamp2" title={r.address ?? ""}>
          {(r.address ?? "").replace(/^(서울특별시|경기도)\s+/, "")}
        </span>
      );
    case "area":
      return r.area_m2 ? `${Math.round(r.area_m2)}㎡` : "";
    case "appraisal":
      return won(r.appraisal_krw);
    case "min":
      return (
        <>
          {won(r.min_price_krw)} <span className="sub">{r.min_rate}%</span>
        </>
      );
    case "failed":
      return r.failed_count ?? 0;
    case "date":
      return (
        <>
          {r.sale_date?.slice(5)} <DDay d={r.d_day} />
        </>
      );
    case "market":
      return r.market_krw ? won(r.market_krw) : "";
    case "signal":
      return r.signal ? (
        <span className={`chip ${r.fatal ? "red" : "orange"} sig-chip`}>{r.signal}</span>
      ) : (
        ""
      );
  }
}

function ProItems() {
  const router = useRouter();
  const sp = useSearchParams();
  const f = useMemo(() => fromQuery(new URLSearchParams(sp.toString())), [sp]);
  const [data, setData] = useState<ProResult | null>(null);
  const [regions, setRegions] = useState<RegionRow[]>([]);
  const [cols, setCols] = useState<ColKey[]>(DEFAULT_COLS);
  const [colOpen, setColOpen] = useState(false);
  // 휴대폰: 조건 칸은 접힌 한 줄로 시작(11/23 M-Search — 첫 화면을 조건이 다 차지했음)
  const [condOpen, setCondOpen] = useState(false);
  const [qText, setQText] = useState(f.q ?? "");
  const [pick, setPick] = useState<string | null>(null);
  const pc = useIsPc();

  useEffect(() => {
    fetchRegions()
      .then(setRegions)
      .catch(() => {});
    try {
      const saved = JSON.parse(localStorage.getItem(COLS_KEY) ?? "null") as ColKey[] | null;
      if (saved?.length) setCols(saved.filter((c) => ALL_COLS.includes(c)));
    } catch {}
  }, []);
  // 조건을 바꿔도 앞 표를 지우지 않고 새 표가 오면 바꿈(깜빡임 없게), 늦게 온 앞 결과는 버림(10/27)
  const fresh = useFresh(); // 지난번 값을 먼저 그린 뒤 새 값이 오면 다시 그림(11/29)
  useEffect(() => {
    let stale = false;
    fetchPro(f)
      .then((r) => !stale && setData(r))
      .catch(
        () =>
          !stale &&
          setData({
            rows: [],
            summary: { n: 0, app_sum: 0, app_avg: 0, app_max: 0, min_sum: 0, all: 0 },
            page: 1,
            limit: 50,
          }),
      );
    return () => {
      stale = true;
    };
  }, [f, fresh]);

  // 조건이 바뀌면 주소창에 그대로 남김(그 주소를 저장·공유하면 같은 조건)
  const set = (patch: Partial<ProFilter>) => {
    const next = { ...f, ...patch, page: patch.page ?? undefined };
    router.replace(`/pro/items?${toQuery(next)}`);
  };
  const toggle = (k: "usage" | "exclude", v: string) => {
    const cur = f[k] ?? [];
    set({ [k]: cur.includes(v) ? cur.filter((x) => x !== v) : [...cur, v] });
  };
  const toggleCol = (c: ColKey) => {
    const next = cols.includes(c)
      ? cols.filter((x) => x !== c)
      : ALL_COLS.filter((x) => x === c || cols.includes(x));
    setCols(next);
    try {
      localStorage.setItem(COLS_KEY, JSON.stringify(next));
    } catch {}
  };
  const num = (v: string) => (v === "" ? undefined : Number(v));
  const sigungus = regions.filter((r) => !f.sido || r.sido === f.sido);
  const s = data?.summary;
  const page = f.page ?? 1;
  const pages = s ? Math.max(1, Math.ceil(s.n / (data?.limit ?? 50))) : 1;
  const sel = {
    fontSize: 14,
    padding: "0 12px",
    height: 40,
    border: 0,
    borderRadius: 12, // 11/22 디자인: 회색 판 40
    background: "var(--panel)",
    color: "var(--text)",
    fontWeight: 600,
  };

  return (
    <main className="page wide pro-page">
      <PageHeader
        title={t.title}
        right={
          pc && (
            <span className="d-flex gap-16 ai-center">
              <button
                type="button"
                onClick={() => void downloadProCsv(f).catch(() => {})}
                className="link"
              >
                {t.csv}
              </button>
              {/* 지도로 보기(11/22 디자인) */}
              <Link href="/pro/map" className="link nowrap">
                {copy.mapView.open}
              </Link>
            </span>
          )
        }
      />

      {!pc && (
        <button
          className="cond-row fold bg-surface"
          aria-expanded={condOpen}
          onClick={() => setCondOpen(!condOpen)}
        >
          <b>{copy.find.cond}</b>
          <span className="sub ellipsis">
            {[
              f.sigungu ?? (f.sido ? f.sido.slice(0, 2) : t.allSido),
              copy.find.source[f.source ?? "all"],
              f.exclude?.length ? `${t.exclude} ${f.exclude.length}` : "",
            ]
              .filter(Boolean)
              .join(" · ")}
          </span>
        </button>
      )}
      {(pc || condOpen) && (
        <section className="section pro-filters">
          <div className="pro-row">
            <select
              value={f.source ?? "all"}
              onChange={(e) =>
                set({
                  source:
                    e.target.value === "all" ? undefined : (e.target.value as "court" | "onbid"),
                })
              }
              style={sel}
              aria-label={copy.find.sourceLabel}
            >
              {(["all", "court", "onbid"] as const).map((k) => (
                <option key={k} value={k}>
                  {copy.find.source[k]}
                </option>
              ))}
            </select>
            <select
              value={f.sido ?? ""}
              onChange={(e) => set({ sido: e.target.value || undefined, sigungu: undefined })}
              style={sel}
            >
              <option value="">{t.allSido}</option>
              <option value="서울특별시">서울</option>
              <option value="경기도">경기</option>
              <option value="인천광역시">인천</option>
            </select>
            <select
              value={f.sigungu ?? ""}
              onChange={(e) => set({ sigungu: e.target.value || undefined })}
              style={sel}
            >
              <option value="">{t.allSigungu}</option>
              {sigungus.map((r) => (
                <option key={`${r.sido}${r.sigungu}`} value={r.sigungu}>
                  {r.sigungu} ({r.items})
                </option>
              ))}
            </select>
            <input
              placeholder={t.search}
              value={qText}
              onChange={(e) => setQText(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && set({ q: qText || undefined })}
              style={{ ...sel, minWidth: 180 }}
            />
            <select
              value={f.sort ?? "deadline"}
              onChange={(e) => set({ sort: e.target.value })}
              style={sel}
            >
              {Object.entries(t.sorts).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
          </div>
          <div className="pro-row">
            <span className="sub">{t.usage}</span>
            {Object.entries(t.usages).map(([k, v]) => (
              <button
                key={k}
                className={`pill pick-pill${f.usage?.includes(k) ? " on" : ""}`}
                onClick={() => toggle("usage", k)}
              >
                {f.usage?.includes(k) ? `✓ ${v}` : v}
              </button>
            ))}
          </div>
          <div className="pro-row">
            <span className="pro-range">
              <span className="sub">{t.failed}</span>
              <input
                type="number"
                min={0}
                value={f.failed_min ?? ""}
                onChange={(e) => set({ failed_min: num(e.target.value) })}
                style={{ ...sel, width: 64 }}
              />
              ~
              <input
                type="number"
                min={0}
                value={f.failed_max ?? ""}
                onChange={(e) => set({ failed_max: num(e.target.value) })}
                style={{ ...sel, width: 64 }}
              />
            </span>
            <span className="pro-range">
              <span className="sub">{t.appraisal}</span>
              <input
                type="number"
                min={0}
                value={f.app_min ?? ""}
                onChange={(e) => set({ app_min: num(e.target.value) })}
                style={{ ...sel, width: 72 }}
              />
              ~
              <input
                type="number"
                min={0}
                value={f.app_max ?? ""}
                onChange={(e) => set({ app_max: num(e.target.value) })}
                style={{ ...sel, width: 72 }}
              />
              <span className="sub">{t.eok}</span>
            </span>
            <select
              value={f.rate_max ?? ""}
              onChange={(e) => set({ rate_max: num(e.target.value) })}
              style={sel}
            >
              <option value="">{t.rateAny}</option>
              {[80, 70, 60, 50, 40].map((x) => (
                <option key={x} value={x}>
                  {t.rateMax(x)}
                </option>
              ))}
            </select>
            <select
              value={f.days_max ?? ""}
              onChange={(e) => set({ days_max: num(e.target.value) })}
              style={sel}
            >
              <option value="">{t.daysAny}</option>
              {[3, 7, 14, 30].map((x) => (
                <option key={x} value={x}>
                  {t.daysMax(x)}
                </option>
              ))}
            </select>
          </div>
          <div className="pro-row">
            <span className="sub">{t.exclude}</span>
            {Object.entries(t.excludes).map(([k, v]) => (
              <button
                key={k}
                className={`pill pick-pill${f.exclude?.includes(k) ? " on" : ""}`}
                onClick={() => toggle("exclude", k)}
              >
                {f.exclude?.includes(k) ? `✓ ${v}` : v}
              </button>
            ))}
          </div>
        </section>
      )}

      {s && (
        <div className="pro-summary">
          <div>
            <b>{s.n.toLocaleString("ko-KR")}</b>
            <span className="sub">{t.sum.n}</span>
          </div>
          <div>
            <b>{won(s.app_sum)}</b>
            <span className="sub">{t.sum.appSum}</span>
          </div>
          <div>
            <b>{won(s.app_avg)}</b>
            <span className="sub">{t.sum.appAvg}</span>
          </div>
          <div>
            <b>{won(s.app_max)}</b>
            <span className="sub">{t.sum.appMax}</span>
          </div>
          <div>
            <b>{won(s.min_sum)}</b>
            <span className="sub">{t.sum.minSum}</span>
          </div>
          <div>
            <b>{s.all ? Math.round((s.n * 100) / s.all) : 0}%</b>
            <span className="sub">{t.sum.share(s.all.toLocaleString("ko-KR"))}</span>
          </div>
        </div>
      )}

      <div className="d-flex jc-between ai-center my-8 mx-0">
        {!pc && (
          <button
            type="button"
            onClick={() => void downloadProCsv(f).catch(() => {})}
            className="link"
          >
            {t.csv}
          </button>
        )}
        <div className="pos-relative pc-only">
          <button className="chip gray b-0 mh-30" onClick={() => setColOpen(!colOpen)}>
            {t.colPick} ›
          </button>
          {colOpen && (
            <div
              className="section pos-absolute m-0 p-10"
              style={{ zIndex: 5, boxShadow: "0 4px 16px rgba(0,0,0,.15)" }}
            >
              {ALL_COLS.map((c) => (
                <label key={c} className="d-flex gap-6 fs-md py-2 px-0 nowrap">
                  <input type="checkbox" checked={cols.includes(c)} onChange={() => toggleCol(c)} />
                  {t.cols[c]}
                </label>
              ))}
            </div>
          )}
        </div>
        <div className="d-flex gap-6 ai-center">
          <button
            className="chip gray b-0 mh-30"
            disabled={page <= 1}
            onClick={() => set({ page: page - 1 })}
          >
            ‹
          </button>
          <span className="sub">
            {page} / {pages}
          </span>
          <button
            className="chip gray b-0 mh-30"
            disabled={page >= pages}
            onClick={() => set({ page: page + 1 })}
          >
            ›
          </button>
        </div>
      </div>

      <div className={pc && pick ? "pc-grid g-58-42" : ""}>
        {/* 11/20: 휴대폰은 표 대신 카드(표는 1,141px 라 가격·기일이 옆으로 밀려 안 보였음) */}
        <section className="section p-0 m-block pro-cards">
          {!data &&
            Array.from({ length: 6 }, (_, i) => (
              <div key={`skc-${i}`} className="pro-card">
                <Delayed>
                  <Sk className="sk-line" />
                </Delayed>
              </div>
            ))}
          {data?.rows.length === 0 && <div className="pro-card sub">{t.empty}</div>}
          {data?.rows.map((r) => (
            <Link
              key={r.item_id}
              prefetch={false}
              href={`/item/${encodeURIComponent(r.item_id)}`}
              className="pro-card"
            >
              <div className="pc-top">
                <span style={r.source === "onbid" ? { color: "var(--blue-text)" } : undefined}>
                  {r.court} {r.case_no}
                  {r.item_no > 1 ? `-${r.item_no}` : ""} · {r.usage}
                </span>
                <DDay d={r.d_day} className="nowrap">
                  {dday(r.d_day)} · {r.sale_date?.slice(5)}
                </DDay>
              </div>
              <div className="pc-addr clamp2">
                {(r.address ?? "").replace(/^(서울특별시|경기도)\s+/, "")}
              </div>
              <div className="pc-price">
                <b>{won(r.min_price_krw)}</b> <span className="sub">{r.min_rate}%</span>
                <span className="sub">
                  {" "}
                  · {t.cols.appraisal} {won(r.appraisal_krw)}
                  {r.failed_count ? ` · ${t.cols.failed} ${r.failed_count}` : ""}
                </span>
              </div>
              {r.signal && (
                <div className={`pc-sig ${r.fatal ? "fatal" : "chip orange"}`}>
                  {r.fatal ? r.signal : `◆ ${r.signal}`}
                </div>
              )}
            </Link>
          ))}
        </section>
        <section className="section p-0 ox-auto pc-only">
          <table className="pro-table items-table">
            <thead>
              <tr>
                {cols.map((c) => (
                  <th key={c}>{t.cols[c]}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {!data &&
                Array.from({ length: 12 }, (_, i) => (
                  <tr key={`sk-${i}`}>
                    {cols.map((c) => (
                      <td key={c}>
                        <Delayed>
                          <Sk className="sk-line" />
                        </Delayed>
                      </td>
                    ))}
                  </tr>
                ))}
              {data?.rows.length === 0 && (
                <tr>
                  <td colSpan={cols.length} className="sub">
                    {t.empty}
                  </td>
                </tr>
              )}
              {data?.rows.map((r) => (
                <tr
                  key={r.item_id}
                  onClick={() => setPick(r.item_id)}
                  className={pick === r.item_id ? "row-on" : ""}
                  style={{ cursor: pc ? "pointer" : undefined }}
                >
                  {cols.map((c) => (
                    <td
                      key={c}
                      className={
                        c === "address" ? "td-addr" : c === "signal" ? "td-sig" : undefined
                      }
                    >
                      {cell(r, c)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </section>
        {pc && pick && (
          <div
            className="pc-sticky oy-auto quiet-scroll"
            style={{ maxHeight: "calc(100dvh - 140px)" }}
          >
            <button className="link" onClick={() => setPick(null)}>
              {t.pickClose}
            </button>
            <PickPanel id={pick} />
          </div>
        )}
      </div>
      <div className="sub">{t.note}</div>
    </main>
  );
}

export default function ProItemsPage() {
  return (
    <Suspense>
      <ProItems />
    </Suspense>
  );
}
