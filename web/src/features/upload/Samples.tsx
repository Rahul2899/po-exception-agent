import { Download, FileText, Mail, ScanLine } from "lucide-react";
import { useEffect } from "react";
import { useLocation } from "react-router-dom";
import { api, apiUrl } from "@/api/client";
import type { Sample } from "@/api/types";
import { useResource } from "@/api/useResource";
import { Button, ErrorNote, SectionTitle, Skeleton } from "@/components/ui";
const KIND = { pdf: { icon: FileText, label: "PDF" }, scan: { icon: ScanLine, label: "Scan" }, email: { icon: Mail, label: "Email" } };
const IMAGE = /\.(png|jpe?g)$/i;
/** A first-page preview when the sample is an image, else a page-shaped mark for its kind. */
function Thumb({ sample }: { sample: Sample }) {
  const Icon = KIND[sample.kind].icon;
  if (IMAGE.test(sample.filename)) return <img src={apiUrl(sample.download_url)} alt="" loading="lazy" className="h-full w-full object-cover object-top" />;
  return <span className="grid h-full place-items-center text-line-strong"><Icon className="size-8" aria-hidden="true" /></span>;
}
/** Ready-made confirmations: submit one, or download it to try the upload yourself. */
export function Samples({ onUse }: { onUse: (s: Sample) => void }) {
  const { data, error, reload } = useResource(api.samples, "samples");
  const { hash } = useLocation();
  useEffect(() => { if (data && hash === "#samples") document.getElementById("samples")?.scrollIntoView({ block: "start" }); }, [data, hash]);
  return (
    <section id="samples" className="mt-10 scroll-mt-4">
      <SectionTitle count={data?.length}>Samples</SectionTitle>
      {error && <ErrorNote message={error.message} onRetry={reload} />}
      <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {!data && !error && Array.from({ length: 3 }, (_, i) => <li key={i}><Skeleton className="h-56" /></li>)}
        {data?.map((s) => {
          const kind = KIND[s.kind];
          return (
            <li key={s.id} className="group flex flex-col overflow-hidden rounded-lg border border-line bg-bg transition-colors hover:border-line-strong">
              <div className="h-28 overflow-hidden border-b border-line bg-canvas">
                <Thumb sample={s} />
              </div>
              <div className="flex flex-1 flex-col p-3">
                <p className="flex items-center gap-2 font-medium"><span className="truncate">{s.title}</span><span className="ml-auto shrink-0 rounded-sm bg-surface-2 px-1.5 text-2xs font-medium text-ink-2">{kind.label}</span></p>
                <p className="mt-0.5 line-clamp-2 text-sm text-ink-2">{s.description}</p>
                <div className="mt-3 flex items-center gap-2 pt-0.5">
                  <Button variant="primary" className="h-7" onClick={() => onUse(s)}>Use</Button>
                  <a href={apiUrl(s.download_url)} download={s.filename} className="inline-flex h-7 items-center gap-1.5 rounded-md px-2 text-sm text-ink-2 hover:bg-surface-2 hover:text-ink">
                    <Download className="size-3.5" aria-hidden="true" />Download
                  </a>
                  <span className="mono ml-auto truncate text-2xs text-muted" title={s.filename}>{s.filename}</span>
                </div>
              </div>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
