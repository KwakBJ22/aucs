"use client";

import { useEffect, useRef, useState } from "react";
import { t } from "@/components/item/shared";

type Doc = import("pdfjs-dist").PDFDocumentProxy;
const FIRST = 2; // 처음 바로 그리는 쪽 수 — 나머지는 내려갈 때

// 서류 PDF를 pdf.js로 창 안에 직접 그림(12/20 대표님): 모든 쪽을 세로로 이어 창 너비에 맞춤 · 저장소 Content-Type 과 상관없음
export function PdfView({ url }: { url: string }) {
  const box = useRef<HTMLDivElement>(null);
  const [doc, setDoc] = useState<Doc | null>(null);
  const [ratio, setRatio] = useState(1.414); // 높이/너비(첫 쪽 기준 — 쪽마다 그릴 때 맞춤)
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let dead = false;
    let task: { destroy: () => Promise<void> } | null = null;
    setDoc(null);
    setFailed(false);
    (async () => {
      const pdfjs = await import("pdfjs-dist");
      pdfjs.GlobalWorkerOptions.workerSrc = new URL(
        "pdfjs-dist/build/pdf.worker.min.mjs",
        import.meta.url,
      ).toString();
      const lt = pdfjs.getDocument({ url });
      task = lt;
      const d = await lt.promise;
      const v = (await d.getPage(1)).getViewport({ scale: 1 });
      if (dead) return;
      setRatio(v.height / v.width);
      setDoc(d);
    })().catch(() => !dead && setFailed(true));
    return () => {
      dead = true;
      void task?.destroy();
    };
  }, [url]);

  if (failed)
    return (
      <p className="sub">
        {t.doc.pdfFail}{" "}
        <a className="link" href={url} target="_blank" rel="noreferrer">
          {t.doc.openFile}
        </a>
      </p>
    );
  return (
    <div ref={box} className="doc-pdf" aria-label={t.doc.title}>
      {doc ? (
        Array.from({ length: doc.numPages }, (_, i) => (
          <PdfPage key={i} doc={doc} n={i + 1} ratio={ratio} />
        ))
      ) : (
        <div className="doc-pdf-page" style={{ aspectRatio: `1 / ${ratio}` }} />
      )}
    </div>
  );
}

function PdfPage({ doc, n, ratio }: { doc: Doc; n: number; ratio: number }) {
  const wrap = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [near, setNear] = useState(n <= FIRST);
  const [own, setOwn] = useState<number | null>(null); // 이 쪽의 실제 높이/너비

  useEffect(() => {
    if (near || !wrap.current) return;
    const io = new IntersectionObserver((e) => e[0]?.isIntersecting && setNear(true), {
      rootMargin: "800px 0px",
    });
    io.observe(wrap.current);
    return () => io.disconnect();
  }, [near]);

  useEffect(() => {
    if (!near || !wrap.current || !canvas.current) return;
    let dead = false;
    let task: { cancel: () => void } | null = null;
    const draw = async () => {
      const page = await doc.getPage(n);
      const w = wrap.current?.clientWidth ?? 0;
      const base = page.getViewport({ scale: 1 });
      if (dead || !w) return;
      const vp = page.getViewport({
        scale: (w / base.width) * Math.min(window.devicePixelRatio || 1, 2),
      });
      const c = canvas.current;
      if (!c) return;
      c.width = vp.width;
      c.height = vp.height;
      setOwn(base.height / base.width);
      const r = page.render({ canvas: c, viewport: vp });
      task = r;
      await r.promise;
    };
    const ro = new ResizeObserver(() => {
      task?.cancel();
      void draw().catch(() => {});
    });
    ro.observe(wrap.current);
    return () => {
      dead = true;
      task?.cancel();
      ro.disconnect();
    };
  }, [near, doc, n]);

  return (
    <div ref={wrap} className="doc-pdf-page" style={{ aspectRatio: `1 / ${own ?? ratio}` }}>
      <canvas ref={canvas} />
    </div>
  );
}
