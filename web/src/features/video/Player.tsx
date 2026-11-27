import { useEffect, useRef, useState } from "react";
import { VIDEO_BASE } from "./useVideoFiles";

interface Chapter { start: number; title: string; text: string }

/** The narrated demo and its chapter transcript. English captions are enabled by default. */
export function Player({ poster }: { poster: boolean }) {
  const video = useRef<HTMLVideoElement>(null);
  const [chapters, setChapters] = useState<Chapter[]>([]);
  useEffect(() => {
    const controller = new AbortController();
    fetch(`${VIDEO_BASE}/chapters.json`, { signal: controller.signal })
      .then(async res => res.ok && res.headers.get("content-type")?.includes("json") ? res.json() : [])
      .then(rows => {
        if (Array.isArray(rows) && rows.every(row => row && Number.isFinite(row.start)
          && typeof row.title === "string" && typeof row.text === "string")) setChapters(rows);
      })
      .catch(() => {}); // Older video bundles can still play without chapters.
    return () => controller.abort();
  }, []);
  useEffect(() => {
    const tracks = video.current?.textTracks;
    const show = () => { for (const t of Array.from(tracks ?? [])) t.mode = "showing"; };
    show();
    tracks?.addEventListener("addtrack", show);
    return () => tracks?.removeEventListener("addtrack", show);
  }, []);
  return (
    <>
    <video ref={video} src={`${VIDEO_BASE}/plumbline-demo.en.mp4`} poster={poster ? `${VIDEO_BASE}/poster.jpg` : undefined} controls playsInline preload="metadata" className="aspect-video w-full border border-line bg-ink">
      <track kind="subtitles" src={`${VIDEO_BASE}/captions.en.vtt`} srcLang="en" label="English" default />
    </video>
    {chapters.length > 0 && <details className="mt-4 rounded-md border border-line bg-bg">
      <summary className="cursor-pointer px-4 py-3 text-sm font-medium">Chapters and transcript</summary>
      <ol className="divide-y divide-line border-t border-line">
        {chapters.map(chapter => <li key={chapter.start} className="px-4 py-3">
          <button type="button" className="link flex items-baseline gap-3 text-left text-sm font-medium" onClick={() => {
            const el = video.current;
            if (!el) return;
            el.currentTime = chapter.start;
            el.focus();
            void el.play().catch(() => el.focus());
          }}>
            <span className="num font-mono text-xs">{Math.floor(chapter.start / 60)}:{String(Math.floor(chapter.start % 60)).padStart(2, "0")}</span>
            {chapter.title}
          </button>
          <p className="mt-1 max-w-prose text-sm text-ink-2">{chapter.text}</p>
        </li>)}
      </ol>
    </details>}
    </>
  );
}
