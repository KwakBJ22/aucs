"use client";

import { useFresh } from "@/lib/api/fresh";
import { Delayed, SkLines, SkRows, SkTable } from "@/components/skeleton";
import { LoadError } from "@/components/load-error";
import { PageHeader } from "@/components/layout/page-header";
import { useIsPc } from "@/lib/use-pc";
import Link from "next/link";
import { Suspense, useEffect, useState } from "react";
import { fetchRegions, type RegionRow } from "@/lib/api/items";
import { fetchMarket, type Market } from "@/lib/api/pro";
import { OnbidMarket, StatTable } from "@/components/pro/market-parts";
import { useRouter, useSearchParams } from "next/navigation";
import { copy } from "@/lib/copy.ko";
import { won } from "@/lib/format";

const t = copy.proMarket;
const MIN_SCORE = 20; // 이보다 적으면 성적을 말하지 않음

function ProMarket() {
  const sp = useSearchParams();
  const router = useRouter();
  const pc = useIsPc();
  const onbid = sp.get("source") === "onbid";
  const [sido, setSido] = useState("");
  const [sigungu, setSigungu] = useState("");
  const [usage, setUsage] = useState<string[]>([]);
  const [months, setMonths] = useState(3);
  const [regions, setRegions] = useState<RegionRow[]>([]);
  const [m, setM] = useState<Market | null>(null);
  const [failed, setFailed] = useState(false);
  const [mKey, setMKey] = useState(""); // 지금 그린 값의 조건 — 조건을 바꾸면 새 값이 올 때까지 지난 값을 흐리게(11/30)
  const [tries, setTries] = useState(0);

  useEffect(() => {
    fetchRegions()
      .then(setRegions)
      .catch(() => {});
  }, []);
  const fresh = useFresh(); // 지난번 값을 먼저 그린 뒤 새 값이 오면 다시 그림(11/29)
  useEffect(() => {
    let stale = false;
    if (onbid) return;
    setFailed(false);
    const k = JSON.stringify([sido, sigungu, usage, months]);
    fetchMarket({ sido: sido || undefined, sigungu: sigungu || undefined, usage, months })
      .then((r) => {
        if (stale) return;
        setM(r);
        setMKey(k);
      })
      .catch(() => !stale && setFailed(true)); // 예전엔 오류를 삼켜서 「불러오는 중」에 멈춰 있었음(11/1)
    return () => {
      stale = true;
    };
  }, [sido, sigungu, usage, months, onbid, tries, fresh]);

  const sel = {
    fontSize: 14,
    padding: "6px 8px",
    border: 0,
    borderRadius: 14,
    background: "var(--panel)",
    color: "var(--text)",
  };
  const sc = m?.scorecard;
  // 11/30 대표님 「시장 분석 로딩 개선」: 처음엔 칸마다 모양 판 · 조건을 바꾸면 지난 값을 흐리게 두고 새 값으로 바꿈
  // (같은 조건을 뒤에서 다시 받을 때는 흐리지 않음)
  const dim =
    m && !failed && mKey !== JSON.stringify([sido, sigungu, usage, months]) ? " mk-busy" : "";
  const waiting = !m && !failed;
  const srcSeg = (cls: string) => (
    <span className={cls} role="group">
      {(["court", "onbid"] as const).map((k) => (
        <button
          key={k}
          className={(k === "onbid") === onbid ? "on" : ""}
          onClick={() => router.replace(k === "onbid" ? "/pro/market?source=onbid" : "/pro/market")}
        >
          {copy.find.source[k]}
        </button>
      ))}
    </span>
  );
  return (
    <main className="page wide pro-page">
      {/* 경매 · 공매: PC 는 제목 줄 오른쪽 작은 판(11/22 디자인) · 휴대폰은 머리 아래 폭 가득(11/23 M-Market) */}
      <PageHeader title={pc ? t.title : t.mTitle} right={pc && srcSeg("scope-seg")} />
      {!pc && srcSeg("seg track")}
      {failed && !onbid && <LoadError onRetry={() => setTries((n) => n + 1)} />}
      {!onbid && (
        <nav className="seg mb-4 pc-none">
          <a href="#region">{t.tabRegion}</a>
          <a href="#cases">{t.cases}</a>
          <a href="#score">{t.score}</a>
        </nav>
      )}
      <section className="section pro-filters">
        <div className="pro-row">
          <select
            value={sido}
            onChange={(e) => (setSido(e.target.value), setSigungu(""))}
            style={sel}
          >
            <option value="">{onbid ? t.onbidAllSido : copy.pro.allSido}</option>
            <option value="서울특별시">서울</option>
            <option value="경기도">경기</option>
            <option value="인천광역시">인천</option>
          </select>
          <select value={sigungu} onChange={(e) => setSigungu(e.target.value)} style={sel}>
            <option value="">{copy.pro.allSigungu}</option>
            {regions
              .filter((r) => !sido || r.sido === sido)
              .map((r) => (
                <option key={`${r.sido}${r.sigungu}`} value={r.sigungu}>
                  {r.sigungu}
                </option>
              ))}
          </select>
          <select value={months} onChange={(e) => setMonths(Number(e.target.value))} style={sel}>
            {[1, 3, 6, 12].map((x) => (
              <option key={x} value={x}>
                {t.months(x)}
              </option>
            ))}
          </select>
        </div>
        <div className="pro-row">
          <span className="sub">{copy.pro.usage}</span>
          {Object.entries(copy.pro.usages).map(([k, v]) => (
            <button
              key={k}
              className={`pill pick-pill${usage.includes(k) ? " on" : ""}`}
              onClick={() =>
                setUsage(usage.includes(k) ? usage.filter((x) => x !== k) : [...usage, k])
              }
            >
              {usage.includes(k) ? `✓ ${v}` : v}
            </button>
          ))}
        </div>
      </section>

      {onbid ? (
        <OnbidMarket sido={sido} sigungu={sigungu} usage={usage} months={months} />
      ) : (
        <>
          <section className={`section q-sec${dim}`} id="score">
            <h2 className="score-label">{t.score}</h2>
            {!sc ? (
              waiting && (
                <Delayed>
                  <SkLines n={3} />
                </Delayed>
              )
            ) : sc.n < MIN_SCORE ? (
              <div className="sub">{t.scoreWait(sc.n, MIN_SCORE)}</div>
            ) : (
              <>
                {/* 11/22 디자인: 큰 한 줄(범위 안 % 파랑) + 낮게 · 범위 안 · 높게 막대 */}
                <p className="score-h">
                  {t.scoreHead}{" "}
                  <b className="c-blue-text">{Math.round((sc.inside * 100) / sc.n)}%</b>{" "}
                  <span className="sub">({t.nCount(sc.n)})</span>
                </p>
                <div className="score-bar" aria-hidden="true">
                  <i className="lo" style={{ width: `${(sc.below * 100) / sc.n}%` }} />
                  <i className="in" style={{ width: `${(sc.inside * 100) / sc.n}%` }} />
                  <i className="hi" style={{ width: `${(sc.above * 100) / sc.n}%` }} />
                </div>
                <div className="score-legend">
                  <span>{t.below(Math.round((sc.below * 100) / sc.n))}</span>
                  <b className="c-blue-text">{t.inside(Math.round((sc.inside * 100) / sc.n))}</b>
                  <span>{t.above(Math.round((sc.above * 100) / sc.n))}</span>
                </div>
              </>
            )}
            <div className="sub mt-4">{t.scoreNote}</div>
            {m && m.misses.length > 0 && (
              <>
                <div className="fs-md fw-7 mt-12">{t.misses}</div>
                {m.misses.map((r) => (
                  <div
                    key={`${r.court}${r.case_no}${r.sale_date}`}
                    className="line-row fs-md miss-row"
                  >
                    <span>
                      {r.item_id ? (
                        <Link prefetch={false} href={`/item/${encodeURIComponent(r.item_id)}`}>
                          {r.court} {r.case_no}
                        </Link>
                      ) : (
                        `${r.court} ${r.case_no}`
                      )}{" "}
                      <span className="sub">
                        {r.sale_date.slice(5)} · {r.address}
                      </span>
                    </span>
                    <span className="nowrap">
                      {t.missRange(Math.round(r.p25), Math.round(r.p75))}{" "}
                      <b className={r.sale_rate > r.p75 ? "c-red" : "c-blue-text"}>
                        {t.missReal(Math.round(r.sale_rate))}
                      </b>
                    </span>
                  </div>
                ))}
              </>
            )}
          </section>

          {waiting && (
            <Delayed>
              <div className="pc-grid g-2x2 q-sec" style={{ rowGap: 12 }}>
                {[0, 1].map((i) => (
                  <section key={i} className="section m-0">
                    <SkLines n={6} />
                  </section>
                ))}
              </div>
            </Delayed>
          )}
          {m && (
            // 두 줄기로 따로 쌓음(11/22 디자인 — 법원별이 길어 왼쪽 아래가 비던 것)
            <div className={`pc-grid g-2x2 q-sec${dim}`} id="region" style={{ rowGap: 12 }}>
              <div>
                <StatTable
                  title={t.byUsage}
                  rows={m.by_usage.map((r) => ({
                    ...r,
                    label: copy.pro.usages[r.usage as keyof typeof copy.pro.usages] ?? t.etc,
                  }))}
                />
                <StatTable
                  title={t.byFailed}
                  rows={m.by_failed.map((r) => ({ ...r, label: t.failed(r.failed) }))}
                />
              </div>
              <div>
                <StatTable
                  title={t.byCourt}
                  rows={m.by_court.map((r) => ({ ...r, label: r.court }))}
                />
                <StatTable
                  title={t.byMonth}
                  rows={m.by_month.map((r) => ({ ...r, label: r.month }))}
                />
              </div>
            </div>
          )}

          <section className={`section q-sec p-0 ox-auto mt-12 market-cases${dim}`} id="cases">
            <div className="pt-14 pb-0 px-14">
              <h2 className="fs-base">{t.cases}</h2>
            </div>
            {waiting && (
              <Delayed>
                <div className="m-block px-14">
                  <SkRows n={6} />
                </div>
                <div className="pc-only px-14 pb-14">
                  <SkTable rows={8} cols={9} />
                </div>
              </Delayed>
            )}
            {/* 11/20: 휴대폰은 표(911px) 대신 카드 */}
            <div className="m-block">
              {m?.cases.map((r) => (
                <Link
                  key={`c-${r.court}${r.case_no}${r.sale_date}${r.address}`}
                  prefetch={false}
                  href={r.item_id ? `/item/${encodeURIComponent(r.item_id)}` : "#cases"}
                  className="pro-card"
                >
                  <div className="pc-top">
                    <span>
                      {r.court} {r.case_no} · {r.usage_name}
                    </span>
                    <span className="nowrap">{r.sale_date.slice(5)}</span>
                  </div>
                  <div className="pc-addr clamp2">{r.address}</div>
                  <div className="pc-price">
                    {t.cols[6]} <b>{won(r.winning_bid_krw)}</b> <b>{Math.round(r.sale_rate)}%</b>
                    <span className="sub">
                      {" "}
                      · {t.cols[5]} {won(r.appraisal_krw)}
                      {r.failed_count ? ` · ${t.cols[8]} ${r.failed_count}` : ""}
                    </span>
                  </div>
                </Link>
              ))}
            </div>
            <div className="pc-only">
              <table className="pro-table">
                <thead>
                  <tr>
                    {t.cols.map((c) => (
                      <th key={c}>{c}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {m?.cases.map((r) => (
                    <tr key={`${r.court}${r.case_no}${r.sale_date}${r.address}`}>
                      <td>{r.sale_date.slice(5)}</td>
                      <td>
                        {r.item_id ? (
                          <Link prefetch={false} href={`/item/${encodeURIComponent(r.item_id)}`}>
                            {r.court} {r.case_no}
                          </Link>
                        ) : (
                          `${r.court} ${r.case_no}`
                        )}
                      </td>
                      <td>{r.usage_name}</td>
                      <td>{r.address}</td>
                      <td>{r.building_area_m2 ? `${Math.round(r.building_area_m2)}㎡` : ""}</td>
                      <td>{won(r.appraisal_krw)}</td>
                      <td>{won(r.winning_bid_krw)}</td>
                      <td>
                        <b>{Math.round(r.sale_rate)}%</b>
                      </td>
                      <td>{r.failed_count ?? 0}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
          <div className="sub mt-8">{t.note}</div>
        </>
      )}
    </main>
  );
}

export default function ProMarketPage() {
  return (
    <Suspense>
      <ProMarket />
    </Suspense>
  );
}
