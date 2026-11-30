"use client";

import Link from "next/link";
import { useState } from "react";
import type { WatchCard } from "@/lib/api/me";
import { copy } from "@/lib/copy.ko";
import { won } from "@/lib/format";

const t = copy.watch;
const pad = (n: number) => String(n).padStart(2, "0");
const dayKey = (y: number, m: number, d: number) => `${y}-${pad(m + 1)}-${pad(d)}`;

// 나의 입찰 달력(11/30 대표님 — 탱크옥션보다 낫게): 관심 물건 매각기일을 한 달 칸에 — 받은 목록 그대로(서버 호출 없음)
export function BidCalendar({ list }: { list: WatchCard[] }) {
  const now = new Date();
  const today = dayKey(now.getFullYear(), now.getMonth(), now.getDate());
  const [[y, m], setYm] = useState<[number, number]>([now.getFullYear(), now.getMonth()]);
  const [pick, setPick] = useState<string | null>(null);
  const byDay = new Map<string, WatchCard[]>();
  for (const c of list) {
    if (!c.sale_date) continue;
    byDay.set(c.sale_date, [...(byDay.get(c.sale_date) ?? []), c]);
  }
  const month = `${y}-${pad(m + 1)}-`;
  const lead = new Date(y, m, 1).getDay();
  const last = new Date(y, m + 1, 0).getDate();
  const cells = [
    ...Array.from({ length: lead }, () => 0),
    ...Array.from({ length: last }, (_, i) => i + 1),
  ];
  const go = (n: number) => {
    const d = new Date(y, m + n, 1);
    setYm([d.getFullYear(), d.getMonth()]);
    setPick(null);
  };
  const days = [...byDay.entries()]
    .filter(([k]) => (pick ? k === pick : k.startsWith(month)))
    .sort(([a], [b]) => a.localeCompare(b));
  return (
    <section className="section">
      <div className="d-flex jc-between ai-center">
        <button className="btn soft sm" onClick={() => go(-1)} aria-label={t.cal.prev}>
          ‹
        </button>
        <h2 className="m-0">{t.cal.title(y, m + 1)}</h2>
        <button className="btn soft sm" onClick={() => go(1)} aria-label={t.cal.next}>
          ›
        </button>
      </div>
      <div className="bid-cal mt-8">
        {t.cal.week.map((w) => (
          <span key={w} className="bid-cal-w">
            {w}
          </span>
        ))}
        {cells.map((d, i) => {
          if (!d) return <span key={`e${i}`} />;
          const k = dayKey(y, m, d);
          const n = byDay.get(k)?.length ?? 0;
          const cls = ["bid-cal-d", k === today && "today", n > 0 && "has", pick === k && "on"]
            .filter(Boolean)
            .join(" ");
          return (
            <button
              key={k}
              className={cls}
              disabled={!n}
              onClick={() => setPick(pick === k ? null : k)}
            >
              {d}
              {n > 0 && <b className="bid-cal-n">{n}</b>}
            </button>
          );
        })}
      </div>
      {days.length === 0 && <p className="sub mt-10">{t.cal.empty}</p>}
      {days.map(([day, l]) => (
        <div key={day} className="cal-day">
          <div className="cal-date">{day.slice(5).replace("-", "/")}</div>
          <div className="cal-list">
            {l.map((c) => (
              <Link
                key={c.item_id}
                prefetch={false}
                href={`/item/${encodeURIComponent(c.item_id)}`}
                className="cal-item"
              >
                <span className="chip gray mr-6">{t.steps[c.step]}</span>
                {c.place} {c.building ?? c.usage ?? ""} · {won(c.min_price_krw)}
              </Link>
            ))}
          </div>
        </div>
      ))}
      {pick && (
        <button className="link mt-6" onClick={() => setPick(null)}>
          {t.cal.all}
        </button>
      )}
    </section>
  );
}
