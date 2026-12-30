"use client";

import Link from "next/link";
import { useState } from "react";
import { BottomSheet } from "@/components/bottom-sheet";
import { meApi } from "@/lib/api/me";
import { useSession } from "@/lib/auth";
import { copy } from "@/lib/copy.ko";

const r = copy.item.report;

// 정보 알리기(DOC-01 · 12/30 대표님 「칸마다 단추를 두면 틀린 데만 찾게 된다」): 내용 칸에는 두지 않고
//   물건 화면 「⋯」 · 고객센터 두 곳에서만 → 관리자 검증 대기(ADM-01), 고치면 포인트(0084)
export function ReportBox({ id, section }: { id?: string; section: string }) {
  const { session } = useSession();
  const [caseNo, setCaseNo] = useState("");
  const [note, setNote] = useState("");
  const [state, setState] = useState<"" | "sending" | "sent" | "fail">("");
  if (!session)
    return (
      <Link href="/login" className="btn secondary mh-44">
        {r.login}
      </Link>
    );
  if (state === "sent") return <p className="sub">{r.thanks}</p>;
  const target = id ?? caseNo.trim();
  const ready = !!target && !!note.trim() && state !== "sending";
  const send = () => {
    if (!ready) return;
    setState("sending");
    meApi
      .report(session.access_token, { item_id: target, section, note: note.trim() })
      .then(() => setState("sent"))
      .catch(() => setState("fail"));
  };
  return (
    <>
      {!id && (
        <label className="d-block fs-md fw-6">
          {r.caseLabel}
          <input
            value={caseNo}
            maxLength={40}
            placeholder={r.casePlaceholder}
            onChange={(e) => setCaseNo(e.target.value)}
            className="memo-box"
          />
        </label>
      )}
      <label className="d-block fs-md fw-6">
        {r.label}
        <textarea
          value={note}
          maxLength={500}
          rows={3}
          placeholder={r.placeholder}
          onChange={(e) => setNote(e.target.value)}
          className="memo-box"
        />
      </label>
      <p className="sub my-6 mx-0">{state === "fail" ? r.fail : r.hint}</p>
      <button className="btn mh-44" disabled={!ready} onClick={send}>
        {r.send}
      </button>
    </>
  );
}

// 물건 화면 맨 위 「⋯」 — 누르면 아래에서 올라오는 창에 정보 알리기
export function ReportMenu({ id }: { id: string }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button className="icon-btn tb-icon" aria-label={r.more} onClick={() => setOpen(true)}>
        <svg width="22" height="22" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
          <circle cx="5" cy="12" r="1.8" />
          <circle cx="12" cy="12" r="1.8" />
          <circle cx="19" cy="12" r="1.8" />
        </svg>
      </button>
      {open && (
        <BottomSheet label={r.open} onClose={() => setOpen(false)}>
          <h2 className="fs-lg mt-0">{r.open}</h2>
          <ReportBox id={id} section="상세" />
        </BottomSheet>
      )}
    </>
  );
}
