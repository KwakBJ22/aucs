"use client";

import { useFresh } from "@/lib/api/fresh";
import { Delayed, SkCards, SkListPage } from "@/components/skeleton";
import Link from "next/link";
import { useEffect, useState } from "react";
import { ItemCard } from "@/components/item-card";
import { LoadError } from "@/components/load-error";
import { NeedLogin } from "@/components/need-login";
import { loadRecent, type Recent } from "@/lib/recent";
import { PageHeader } from "@/components/layout/page-header";
import { MOVABLE, WorkspacePanel } from "@/components/workspace-panel";
import { meApi, WATCH_STEPS, type WatchCard, type WatchStep } from "@/lib/api/me";
import { useSession } from "@/lib/auth";
import { copy } from "@/lib/copy.ko";
import { dday, won } from "@/lib/format";
import { DDay } from "@/components/dday";
import { useIsPc } from "@/lib/use-pc";
import { BidCalendar } from "@/components/bid-calendar";

const t = copy.watch;

// 휴대폰: 단계 칩 누르면 바꿀 단계가 펼쳐짐
function StepRow({
  c,
  onMove,
  onCompare,
}: {
  c: WatchCard;
  onMove: (s: WatchStep) => void;
  onCompare: () => void;
}) {
  const [open, setOpen] = useState(false);
  const choices = c.step === "result" ? (["after"] as WatchStep[]) : MOVABLE;
  return (
    <div className="pt-0 pb-12 pl-48 pr-0 d-flex gap-8 f-wrap ai-center">
      {c.last_result && <div className="w-full fs-sm fw-6">{resultLine(c.last_result)}</div>}
      {!open ? (
        <>
          {c.changed && (
            <span className="chip orange" title={t.changedHint}>
              {t.changed}
            </span>
          )}
          {/* 칩 둘까지 + 나머지는 글자 링크(08-look 5절) */}
          {c.step === "result" ? (
            <Link href={`/me#rec-${c.item_id}`} className="link">
              {t.resultShort}
            </Link>
          ) : (
            <button className="btn soft sm" onClick={() => setOpen(true)}>
              {t.steps[c.step]} ▾
            </button>
          )}
          <Link href={`/watch/${encodeURIComponent(c.item_id)}`} className="link">
            {copy.ws.open}
          </Link>
          {c.step !== "result" && (
            <button className={`pill${c.in_compare ? " on" : ""}`} onClick={onCompare}>
              {c.in_compare ? copy.compare.added : copy.compare.add}
            </button>
          )}
        </>
      ) : (
        <>
          <div className="sub w-full m-0">{t.moveHint}</div>
          {choices.map((s) => (
            <button
              key={s}
              className={`pill${s === c.step ? " on" : ""}`}
              onClick={() => {
                setOpen(false);
                if (s !== c.step) onMove(s);
              }}
            >
              {t.steps[s]}
            </button>
          ))}
        </>
      )}
    </div>
  );
}

// PC 보드의 작은 카드
// 기일이 지난 관심 물건의 결과 한 줄(11/1) — 예전엔 낙찰돼도 「감정가보다 … 낮음」만 보였음
function resultLine(r: NonNullable<WatchCard["last_result"]>): string {
  const d = r.date.slice(5).replace("-", "/");
  if (r.result === "sold" && r.winning_bid_krw)
    return copy.outcome.sold(d, won(r.winning_bid_krw), r.sale_rate);
  return copy.outcome.other(d, RESULT_KO[r.result] ?? r.result);
}
const RESULT_KO: Record<string, string> = {
  failed: "유찰",
  withdrawn: "취하",
  changed: "변경",
  sold: "매각",
};

function BoardCard({ c, on, onPick }: { c: WatchCard; on: boolean; onPick: () => void }) {
  return (
    <button className={`board-card${on ? " on" : ""}`} onClick={onPick}>
      <span className="sub m-0 fs-xs">
        <DDay d={c.d_day} /> · {c.court}
        {c.changed && (
          <b className="c-amber" title={t.changedHint}>
            {" "}
            · {t.changed}
          </b>
        )}
      </span>
      <span className="clamp2 fs-sm fw-6 mt-2">
        {c.building?.split(" ")[0] ?? c.usage} <span className="sub">{c.place}</span>
      </span>
      <span className="fs-base fw-7 d-block mt-4">{won(c.min_price_krw)}</span>
      {c.in_compare && <span className="chip green mt-6">{copy.compare.added}</span>}
    </button>
  );
}

export default function Watch() {
  const { session, ready } = useSession();
  const pc = useIsPc();
  const [list, setList] = useState<WatchCard[] | null>(null);
  const fresh = useFresh(); // 지난번 자료를 먼저 그리고, 새 자료가 오면 다시 그림
  const [only, setOnly] = useState<WatchStep | null>(null);
  const [msg, setMsg] = useState("");
  const [pick, setPick] = useState<string | null>(null);
  const [view, setView] = useState<"board" | "table" | "cal">("board"); // PC 보드 · 표 · 달력, 휴대폰은 목록 · 달력
  const [onlyChanged, setOnlyChanged] = useState(false);
  const [failed, setFailed] = useState(false);
  const [tries, setTries] = useState(0);
  const [recent, setRecent] = useState<Recent[] | null>(null); // 「최근 본」을 펼쳤을 때만

  useEffect(() => {
    if (!session) return;
    setFailed(false);
    meApi
      .watch(session.access_token)
      .then((l) => {
        setList(l);
        setPick((p) => p ?? l[0]?.item_id ?? null);
      })
      .catch(() => setFailed(true));
  }, [session, tries, fresh]);

  if (!ready)
    return (
      <main className="page">
        <SkListPage />
      </main>
    );
  if (!session) return <NeedLogin title={copy.tabs.watch} />;
  const token = session.access_token;

  const move = (id: string, step: WatchStep) => {
    setList((l) => l?.map((x) => (x.item_id === id ? { ...x, step } : x)) ?? l);
    meApi.setStep(token, id, step).catch(() => {});
  };
  const toggleCompare = (c: WatchCard) => {
    const on = !c.in_compare;
    if (on && (list?.filter((x) => x.in_compare).length ?? 0) >= 5) {
      setMsg(copy.compare.full(5));
      return;
    }
    setMsg("");
    setList((l) => l?.map((x) => (x.item_id === c.item_id ? { ...x, in_compare: on } : x)) ?? l);
    (on ? meApi.addCompare : meApi.removeCompare)(token, c.item_id).catch(() => {});
  };
  const inCompare = list?.filter((x) => x.in_compare).length ?? 0;
  const count = (s: WatchStep) => list?.filter((x) => x.step === s).length ?? 0;
  const header = (
    <PageHeader
      title={t.title}
      sub={list ? t.summary(list.length, inCompare) : undefined}
      right={
        <div className="d-flex gap-12 ai-center">
          <button
            className={`pill${recent ? " on" : ""}`}
            onClick={() => setRecent(recent ? null : loadRecent())}
          >
            {t.recent}
          </button>
          <Link href="/compare" className="link">
            {copy.compare.title} {inCompare}
          </Link>
        </div>
      }
    />
  );
  // 최근 본 물건(이 기기) — 관심에 안 담은 것도 다시 찾기 쉽게
  const recentBox = recent && (
    <section className="section">
      <h2>{t.recent}</h2>
      {recent.length === 0 && <p className="sub">{t.recentEmpty}</p>}
      {recent.map((r) => (
        <Link
          key={r.id}
          prefetch={false}
          href={`/item/${encodeURIComponent(r.id)}`}
          className="line-row go fs-md c-inherit"
        >
          {r.label}
        </Link>
      ))}
    </section>
  );
  const errorBox = failed && !list && <LoadError onRetry={() => setTries((n) => n + 1)} />;
  const waitBox = !failed && !list && session && (
    <Delayed>
      <section className="section">
        <SkCards n={4} />
      </section>
    </Delayed>
  );
  const empty = list && list.length === 0 && (
    <section className="section">
      <p className="sub">{t.empty}</p>
      <Link href="/find" className="link">
        {copy.find.title}
      </Link>
    </section>
  );

  // PC: 단계 7칸 보드(또는 표) + 오른쪽 40% 작업 공간 전부
  if (pc)
    return (
      <main className="page wide">
        {header}
        {recentBox}
        {errorBox}
        {waitBox}
        {waitBox}
        {msg && <div className="sub c-amber">{msg}</div>}
        {empty}
        {list && list.length > 0 && (
          <div className="pc-grid g-60-40">
            <section className="section mt-0">
              <div className="d-flex jc-between ai-center">
                <h2>{t.boardTitle}</h2>
                {/* 보드 · 표(11/22 디자인 — 회색 판 안 흰 칸) */}
                <span className="scope-seg" role="group">
                  <button className={view === "board" ? "on" : ""} onClick={() => setView("board")}>
                    {t.boardShort}
                  </button>
                  <button className={view === "table" ? "on" : ""} onClick={() => setView("table")}>
                    {t.tableShort}
                  </button>
                  <button className={view === "cal" ? "on" : ""} onClick={() => setView("cal")}>
                    {t.cal.short}
                  </button>
                </span>
              </div>
              {view === "cal" ? (
                <BidCalendar list={list} />
              ) : view === "table" ? (
                <div className="ox-auto mt-8">
                  <table className="pro-table">
                    <thead>
                      <tr>
                        <th>{t.cols.step}</th>
                        <th>{t.cols.date}</th>
                        <th>{t.cols.place}</th>
                        <th>{t.cols.min}</th>
                        <th>{t.cols.compare}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {list.map((c) => (
                        <tr
                          key={c.item_id}
                          onClick={() => setPick(c.item_id)}
                          className={`${pick === c.item_id ? "row-on" : ""} cur-pointer`}
                        >
                          <td>{t.steps[c.step]}</td>
                          <td>
                            {dday(c.d_day)} {c.sale_date}
                          </td>
                          <td>
                            {c.court} {c.case_no} · {c.place} {c.building ?? c.usage}
                          </td>
                          <td>{won(c.min_price_krw)}</td>
                          <td>
                            <button
                              className={`pill${c.in_compare ? " on" : ""}`}
                              onClick={(e) => {
                                e.stopPropagation();
                                toggleCompare(c);
                              }}
                            >
                              {c.in_compare ? copy.compare.added : copy.compare.add}
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <div className="board">
                  {WATCH_STEPS.map((s) => (
                    <div key={s} className={`board-col${count(s) === 0 ? " empty" : ""}`}>
                      <div className="board-head">
                        {t.steps[s]} <span className="sub">{count(s)}</span>
                      </div>
                      {list
                        .filter((x) => x.step === s)
                        .map((c) => (
                          <BoardCard
                            key={c.item_id}
                            c={c}
                            on={pick === c.item_id}
                            onPick={() => setPick(c.item_id)}
                          />
                        ))}
                    </div>
                  ))}
                </div>
              )}
              <div className="sub mt-8">{t.boardHint}</div>
            </section>
            <div
              className="pc-sticky oy-auto quiet-scroll"
              style={{ maxHeight: "calc(100dvh - 140px)" }}
            >
              {pick && (
                <WorkspacePanel
                  key={pick}
                  id={pick}
                  token={token}
                  all
                  onStep={(s) => move(pick, s)}
                />
              )}
            </div>
          </div>
        )}
      </main>
    );

  const nChanged = list?.filter((x) => x.changed).length ?? 0;
  const shownList = onlyChanged ? (list?.filter((x) => x.changed) ?? null) : list;
  const groups = WATCH_STEPS.filter((s) =>
    only ? s === only : (shownList?.some((x) => x.step === s) ?? false),
  );
  return (
    <main className="page">
      {header}
      {recentBox}
      {errorBox}
      {msg && <div className="sub c-amber mb-6">{msg}</div>}
      {list && list.length > 0 && (
        <div className="d-flex gap-8 ox-auto quiet-scroll py-4">
          <button
            className={`pill${only === null ? " on" : ""}`}
            onClick={() => {
              setOnly(null);
              setOnlyChanged(false);
            }}
          >
            {t.all} {list.length}
          </button>
          {nChanged > 0 && (
            <button
              className={`pill${onlyChanged ? " on" : ""}`}
              onClick={() => setOnlyChanged(!onlyChanged)}
              title={t.changedHint}
            >
              {t.changed} {nChanged}
            </button>
          )}
          <button
            className={`pill${view === "cal" ? " on" : ""}`}
            onClick={() => setView(view === "cal" ? "board" : "cal")}
          >
            {t.cal.short}
          </button>
          {WATCH_STEPS.filter((s) => count(s) > 0).map((s) => (
            <button
              key={s}
              className={`pill${only === s ? " on" : ""}`}
              onClick={() => setOnly(only === s ? null : s)}
            >
              {t.steps[s]} {count(s)}
            </button>
          ))}
        </div>
      )}
      {empty}
      {view === "cal" && list && list.length > 0 && <BidCalendar list={list} />}
      {view !== "cal" &&
        shownList &&
        groups.map((s) => (
          <section key={s} className="section pt-12 pb-0">
            <h2>
              {t.steps[s]} <span className="sub">{count(s)}</span>
            </h2>
            {shownList
              .filter((x) => x.step === s)
              .map((c) => (
                <div key={c.item_id}>
                  <ItemCard c={c} />
                  <StepRow
                    c={c}
                    onMove={(st) => move(c.item_id, st)}
                    onCompare={() => toggleCompare(c)}
                  />
                </div>
              ))}
          </section>
        ))}
    </main>
  );
}
