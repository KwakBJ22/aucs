"use client";

import { parseTime } from "@/lib/format";
import { Delayed, SkRows } from "@/components/skeleton";
import { useCallback, useEffect, useState } from "react";
import {
  adminApi,
  type Collect,
  type CollectReport,
  type ErrorRow,
  type Jobs,
  type PcStatus,
} from "@/lib/api/admin";
import { copy } from "@/lib/copy.ko";
import { errText, useAdmin, when } from "./ctx";

const t = copy.admin;

// 2 작업·수집: 작업별 마지막 실행 + 14일 모양, 다시 돌리기 요청, 오류 묶음
export function JobsView() {
  const { token, say, can } = useAdmin();
  const [d, setD] = useState<Jobs | null>(null);
  const [errs, setErrs] = useState<ErrorRow[]>([]);
  const [col, setCol] = useState<Collect | null>(null);
  const [reps, setReps] = useState<CollectReport[]>([]);
  const [pcs, setPcs] = useState<PcStatus[]>([]);
  const [pick, setPick] = useState("daily");
  const load = useCallback(() => {
    adminApi
      .screen(token, "jobs")
      .then((x) => {
        setD(x.jobs);
        setErrs(x.errors);
        setCol(x.collect);
        setReps(x.reports ?? []);
        setPcs(x.pcs ?? []);
      })
      .catch((e) => say(errText(e)));
  }, [token, say]);
  useEffect(load, [load]);
  if (!d)
    return (
      <Delayed>
        <SkRows n={8} />
      </Delayed>
    );
  const op = can("operator");
  return (
    <>
      {pcs.length > 0 && <PcTable pcs={pcs} />}
      {reps.length > 0 && <ReportsView r={reps} />}
      {col && <CollectView c={col} />}
      {op && (
        <section className="section">
          <h2>{t.request}</h2>
          <p className="sub">{t.requestNote}</p>
          <div className="adm-line mt-8">
            <select className="adm-input" value={pick} onChange={(e) => setPick(e.target.value)}>
              {Object.entries(d.requestable).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
            <button
              className="adm-btn primary"
              onClick={() =>
                adminApi
                  .requestJob(token, pick)
                  .then((r) => {
                    say(r.dup ? t.requestDup : t.requestOk);
                    load();
                  })
                  .catch((e) => say(errText(e)))
              }
            >
              {t.requestGo}
            </button>
          </div>
          {d.requests.slice(0, 5).map((r) => (
            <div key={r.req_id} className="adm-row sub">
              <span>{d.requestable[r.job_key] ?? r.job_key}</span>
              <span>{t.reqStatus[r.status] ?? r.status}</span>
              <span>{when(r.requested_at)}</span>
            </div>
          ))}
        </section>
      )}
      <section className="section">
        <h2>{t.jobs}</h2>
        {d.jobs.map((j) => (
          <details key={j.job_id} className="adm-job">
            <summary>
              <span className="adm-job-name">{j.name_ko}</span>
              <span className="adm-days">
                {Array.from({ length: 14 }, (_, i) => {
                  const day = new Date(parseTime(d.first_day).getTime() + i * 864e5)
                    .toISOString()
                    .slice(0, 10);
                  const s = j.days.find((x) => x.day === day)?.s ?? "none";
                  return <i key={day} className={s} title={day} />;
                })}
              </span>
              <span
                className={`chip ${j.status === "ok" ? "green" : j.status ? "orange" : "gray"}`}
              >
                {j.status ? (t.statusName[j.status] ?? j.status) : t.never}
              </span>
            </summary>
            <p className="sub">
              {when(j.started_at)} ~ {when(j.finished_at)} ·{" "}
              {j.item_count?.toLocaleString("ko-KR") ?? "-"}
              {t.unit}
            </p>
            {j.message && <p className="sub adm-msg">{j.message}</p>}
          </details>
        ))}
      </section>
      <section className="section">
        <h2>{t.errors}</h2>
        {errs.length === 0 && <p className="sub">{t.none}</p>}
        {errs.map((e) => (
          <details key={`${e.side}-${e.message}`} className="adm-job">
            <summary>
              <b className="adm-red-text">{t.errorSide[e.side] ?? e.side}</b>
              <span className="ellipsis">{e.message}</span>
              <span className="sub">{t.errorLine(e.n, e.devices)}</span>
            </summary>
            <p className="sub">
              {e.path ?? ""} · {when(e.last_at)}
            </p>
            {e.stack && <pre className="adm-pre">{e.stack}</pre>}
            {op && (
              <button
                className="adm-btn"
                onClick={() =>
                  adminApi
                    .errorFixed(token, e.side, e.message)
                    .then(() => {
                      say(t.fixedOk);
                      load();
                    })
                    .catch((x) => say(errText(x)))
                }
              >
                {t.errorFix}
              </button>
            )}
          </details>
        ))}
      </section>
    </>
  );
}

// 12/28 대표님: PC · 주소를 한눈에 — 휴대폰에서도 보이게 PC 가 칸, 항목이 줄
function PcTable({ pcs }: { pcs: PcStatus[] }) {
  const s = t.pcTable;
  const n = (v: number | null) => (v == null ? s.none : v.toLocaleString("ko-KR"));
  const rows: [string, (p: PcStatus) => React.ReactNode][] = [
    [
      s.warn,
      (p) => (
        <>
          {p.warn_hotspot_ip && <span className="chip red">{s.warnHotspot}</span>}
          {p.warn_same_ip && <span className="chip red">{s.warnSameIp}</span>}
          {p.blocked_today && <span className="chip red">{s.blocked}</span>}
          {!p.warn_hotspot_ip && !p.warn_same_ip && !p.blocked_today && s.none}
        </>
      ),
    ],
    [s.role, (p) => p.role ?? s.none],
    [s.docs, (p) => (p.docs_on ? s.on : s.off)],
    [s.kapa, (p) => p.kapa_state],
    [s.got, (p) => `${n(p.kapa_today)} / ${n(p.kapa_cap)}`],
    [s.got3, (p) => n(p.kapa_3day)],
    [s.left, (p) => n(p.kapa_left ?? null)],
    [s.req, (p) => s.reqLine(p.req_today, p.peak_min)],
    [s.level, (p) => p.level],
    [s.ip, (p) => p.last_ip ?? s.none],
    [
      s.wifi,
      (p) =>
        p.is_hotspot == null ? s.none : `${p.ssid ?? s.noName}${p.is_hotspot ? s.hotspot : ""}`,
    ],
    [s.queue, (p) => (p.queue_n == null ? s.none : s.queueLine(p.queue_n, Number(p.queue_mb)))],
    [s.ocr, (p) => n(p.ocr_left)],
    [s.seen, (p) => when(p.last_seen_at)],
    [s.stateAt, (p) => when(p.state_at)],
    [s.rev, (p) => p.last_rev ?? s.none],
  ];
  return (
    <section className="section">
      <h2>{s.title}</h2>
      <table className="adm-pcs">
        <thead>
          <tr>
            <th />
            {pcs.map((p) => (
              <th key={p.hostname} className={p.stale ? "is-stale" : undefined}>
                {p.pc ? s.pc(p.pc) : p.hostname}
                {p.stale && p.state_age != null && <div>{s.old(p.state_age)}</div>}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map(([head, cell]) => (
            <tr key={head}>
              <th>{head}</th>
              {pcs.map((p) => (
                <td key={p.hostname} className={p.stale ? "is-stale" : undefined}>
                  {cell(p)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

// 11/29 대표님: 매일 아침 · 밤 수집 보고 — 보고 조정할 것이 있으면 대표님이 다시 지시
function ReportsView({ r }: { r: CollectReport[] }) {
  return (
    <section className="section">
      <h2>{t.reports}</h2>
      <p className="sub">{t.reportsNote}</p>
      {r.map((x) => (
        <div key={`${x.day}-${x.kind}`} className="mt-10">
          <h3>{x.body.title}</h3>
          <p className="sub fs-xs">{x.body.at}</p>
          {x.body.sections.map((s) => (
            <div key={s.head} className="mt-8">
              <div className="fw-6">{s.head}</div>
              {s.lines.map((l) => (
                <p key={l} className="sub my-0">
                  {l}
                </p>
              ))}
            </div>
          ))}
        </div>
      ))}
    </section>
  );
}

// 11/29 대표님: 「멈춤으로 정리」 자리에 — 두 PC 가 잘 도는지 · 얼마나 남았는지를 한눈에(밤 00~06시는 법원이 닫혀 늦음 표시 안 함)
function CollectView({ c }: { c: Collect }) {
  const now = new Date();
  const open = now.getHours() >= 7;
  const pcs = [c.pc1_at, c.pc2_at].map((at) => {
    const late = !at || (open && now.getTime() - parseTime(at).getTime() > c.pc2_late_min * 6e4);
    return { at, late };
  });
  return (
    <section className="section">
      <h2>{t.collect}</h2>
      <p className="sub">{t.collectNote}</p>
      {pcs.map((p, i) => (
        <div key={t.pcName[i]} className="adm-row">
          <span>{t.pcName[i]}</span>
          <span className="sub">{p.at ? when(p.at) : t.pcNone}</span>
          <span className={`chip ${p.late ? "orange" : "green"}`}>
            {p.late ? t.pcLate : t.pcOk}
          </span>
        </div>
      ))}
      <div className="adm-row">
        <span>{t.block}</span>
        <span className="sub ellipsis">
          {c.block ? `${when(c.block.started_at)} · ${c.block.message}` : t.blockNone}
        </span>
      </div>
      {c.backlog.map((b) => (
        <div key={b.key} className="adm-row">
          <span>{t.backlogName[b.key] ?? b.key}</span>
          <span className="sub">{t.backlogLine(b.left, b.got)}</span>
        </div>
      ))}
    </section>
  );
}
