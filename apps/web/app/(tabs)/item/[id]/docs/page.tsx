"use client";

import { Suspense, useEffect, useState } from "react";
import { useParams, usePathname, useRouter, useSearchParams } from "next/navigation";
import { LoadError } from "@/components/load-error";
import { DocSheet } from "@/components/item/doc-sheet";
import { Delayed, SkLines } from "@/components/skeleton";
import { fetchItem, SHEET_TABS, type ItemDetail, type SheetTab } from "@/lib/api/items";
import { copy } from "@/lib/copy.ko";

// 서류 원본 새 창(12/20 대표님): 물건 화면은 그대로 두고 새 탭에서 — 로그인 확인은 item/[id]/layout.tsx
function Docs() {
  const id = decodeURIComponent(String(useParams().id));
  const q = useSearchParams();
  const router = useRouter();
  const path = usePathname();
  const [d, setD] = useState<ItemDetail | null | undefined>(undefined);
  const asked = q.get("kind");
  const kind = (SHEET_TABS as readonly string[]).includes(asked ?? "")
    ? (asked as SheetTab)
    : SHEET_TABS[0];
  useEffect(() => {
    fetchItem(id)
      .then(setD)
      .catch(() => setD(null));
  }, [id]);
  if (d === null) return <LoadError onRetry={() => window.location.reload()} />;
  return (
    <main className="page narrow">
      <div className="topbar">
        <b className="fs-lg">{d ? `${d.case_no} · ${d.place}` : copy.item.doc.title}</b>
      </div>
      {d === undefined ? (
        <Delayed>
          <SkLines n={8} />
        </Delayed>
      ) : (
        <DocSheet d={d} kind={kind} onKind={(k) => router.push(`${path}?kind=${k}`)} />
      )}
    </main>
  );
}

export default function DocsPage() {
  return (
    <Suspense>
      <Docs />
    </Suspense>
  );
}
