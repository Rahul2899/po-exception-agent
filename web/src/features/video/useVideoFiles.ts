import { useEffect, useState } from "react";
export const VIDEO_BASE = "/video";
export const FILES = ["plumbline-demo.en.mp4", "captions.en.vtt", "poster.jpg"] as const;
export type VideoFile = (typeof FILES)[number];
/** Which of the video files exist. A single-page-app host answers a missing file with index.html, so the content type is checked too. */
export function useVideoFiles(): Record<VideoFile, boolean> | null {
  const [found, setFound] = useState<Record<VideoFile, boolean> | null>(null);
  useEffect(() => {
    let live = true;
    const probe = (f: VideoFile) => fetch(`${VIDEO_BASE}/${f}`, { method: "HEAD" }).then((r) => r.ok && !(r.headers.get("content-type") ?? "").includes("text/html"), () => false);
    Promise.all(FILES.map(probe)).then((ok) => live && setFound(Object.fromEntries(FILES.map((f, i) => [f, ok[i]])) as Record<VideoFile, boolean>));
    return () => { live = false; };
  }, []);
  return found;
}
