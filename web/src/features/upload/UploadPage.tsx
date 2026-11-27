import { ClipboardPaste, FileText, FileUp, FlaskConical, Image, Mail, X } from "lucide-react";
import { useRef, useState, type DragEvent } from "react";
import { ApiError, api, announceChange } from "@/api/client";
import { Button, ErrorNote } from "@/components/ui";
import { cx } from "@/lib/format";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { Progress } from "./Progress";
import { Samples } from "./Samples";
import { Sandbox } from "./Sandbox";
const ACCEPT = ".pdf,.png,.jpg,.jpeg,.eml,.txt";
const ICON: Record<string, typeof FileText> = { pdf: FileText, png: Image, jpg: Image, jpeg: Image, eml: Mail, txt: Mail };
/** Plain reasons for the refusals the API can give; anything else shows the server's own sentence. */
const REFUSAL: Record<number, string> = {
  413: "These files are too large for one upload. Try fewer or smaller files.",
  415: "That file type cannot be read. Use PDF, PNG, JPG, .eml or .txt.",
  429: "Too many documents at once. Wait a minute and try again.",
  503: "The reader is not available right now. Try again in a moment.",
};
export const refusal = (e: unknown) => (e instanceof ApiError && REFUSAL[e.status]) || (e as Error).message;
const ext = (f: File) => f.name.split(".").pop()?.toLowerCase() ?? "";
const kb = (n: number) => (n < 1024 * 1024 ? `${Math.max(1, Math.round(n / 1024))} KB` : `${(n / 1024 / 1024).toFixed(1)} MB`);
function FileChips({ files, remove }: { files: File[]; remove: (i: number) => void }) {
  return (
    <ul className="mt-3 flex flex-wrap gap-2">
      {files.map((f, i) => {
        const Icon = ICON[ext(f)] ?? FileText;
        return (
          <li key={`${f.name}-${i}`} className="pop-in flex h-8 max-w-full items-center gap-2 rounded-md border border-line bg-bg pl-2.5 pr-1 text-sm">
            <Icon className="size-4 shrink-0 text-muted" aria-hidden="true" />
            <span className="truncate">{f.name}</span>
            <span className="num shrink-0 text-xs text-muted">{kb(f.size)}</span>
            <button type="button" aria-label={`Remove ${f.name}`} onClick={() => remove(i)} className="grid size-6 place-items-center rounded-sm text-muted hover:bg-surface-2 hover:text-ink"><X className="size-3.5" /></button>
          </li>
        );
      })}
    </ul>
  );
}
function Dropzone({ add }: { add: (files: File[]) => void }) {
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const drop = (e: DragEvent) => { e.preventDefault(); setOver(false); add([...e.dataTransfer.files]); };
  return (
    <div onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)} onDrop={drop}
      className={cx("flex flex-col items-center justify-center rounded-lg border-[1.5px] border-dashed px-6 py-12 text-center transition-colors", over ? "border-brand bg-brand-soft" : "border-line-strong bg-canvas")}>
      <span className={cx("grid size-11 place-items-center rounded-lg border bg-bg transition-transform", over ? "scale-110 border-brand text-brand" : "border-line text-muted")}><FileUp className="size-5" /></span>
      <p className="mt-4 text-md font-medium">Drop an order confirmation here</p>
      <p className="mt-1 text-sm text-ink-2">
        or <button type="button" className="link font-medium" onClick={() => input.current?.click()}>choose files</button>
      </p>
      <p className="mt-3 text-xs text-muted">PDF, PNG or JPG scan, .eml or .txt. Several files count as one confirmation.</p>
      <input ref={input} type="file" multiple accept={ACCEPT} className="sr-only" tabIndex={-1} onChange={(e) => { add([...(e.target.files ?? [])]); e.target.value = ""; }} />
    </div>
  );
}
/** Add a document by hand (files and/or pasted email) for testing, then watch the agent check it. */
export default function UploadPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const initialMode = searchParams.get("mode") === "create" ? "sandbox" : "upload";
  const initialPo = searchParams.get("po") ?? undefined;
  const initialSupplier = searchParams.get("supplier") ?? undefined;
  const [tab, setTab] = useState<"upload" | "sandbox">(initialMode);
  const [files, setFiles] = useState<File[]>([]);
  const [email, setEmail] = useState("");
  const [pasting, setPasting] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const job = useParams().id;
  const navigate = useNavigate();
  const switchTab = (next: "upload" | "sandbox") => {
    setTab(next);
    setSearchParams((p) => { if (next === "sandbox") p.set("mode", "create"); else p.delete("mode"); return p; }, { replace: true });
  };
  const start = async (submit: () => Promise<{ id: string }>, label: string) => {
    setBusy(true);
    setError(null);
    try {
      const { id } = await submit();
      announceChange();
      navigate(`/upload/${encodeURIComponent(id)}`, { state: { label } });
    } catch (e) {
      setError(refusal(e));
    }
    setBusy(false);
  };
  if (job) return <Progress key={job} id={job} />;
  const ready = files.length > 0 || email.trim().length > 0;
  return (
    <div className="thin-scroll h-full overflow-y-auto">
      <div className="mx-auto max-w-[56rem] px-4 py-5 sm:px-6">
        <div className="mb-4 flex flex-wrap items-center gap-3">
          <div>
            <h1 className="text-lg">Add document</h1>
            <p className="mt-0.5 text-sm text-muted">Upload a confirmation or create your own PO and inject a supplier reply to see how Plumbline catches issues.</p>
          </div>
          <div role="tablist" aria-label="Test mode" className="ml-auto flex rounded-md bg-surface-2 p-0.5">
            <button role="tab" type="button" aria-selected={tab === "upload"} onClick={() => switchTab("upload")}
              className={cx("flex h-8 items-center gap-1.5 rounded-[5px] px-3 text-xs font-medium transition", tab === "upload" ? "bg-bg text-ink shadow-[0_0_0_1px_var(--line)]" : "text-ink-2 hover:text-ink")}>
              <FileUp className="size-3.5" aria-hidden="true" />Upload confirmation
            </button>
            <button role="tab" type="button" aria-selected={tab === "sandbox"} onClick={() => switchTab("sandbox")}
              className={cx("flex h-8 items-center gap-1.5 rounded-[5px] px-3 text-xs font-medium transition", tab === "sandbox" ? "bg-bg text-ink shadow-[0_0_0_1px_var(--line)]" : "text-ink-2 hover:text-ink")}>
              <FlaskConical className="size-3.5" aria-hidden="true" />Create PO &amp; test
            </button>
          </div>
        </div>
        {tab === "sandbox" ? (
          <Sandbox onStarted={start} initialPo={initialPo} initialSupplier={initialSupplier} />
        ) : (
          <>
            <Dropzone add={(more) => setFiles((f) => [...f, ...more])} />
            <FileChips files={files} remove={(i) => setFiles((f) => f.filter((_, j) => j !== i))} />
            {pasting
              ? <textarea autoFocus value={email} onChange={(e) => setEmail(e.target.value)} rows={6} placeholder="Paste the supplier's email here"
                  aria-label="Email text" className="input thin-scroll mt-3 h-auto w-full resize-y py-2 font-mono text-sm leading-relaxed" />
              : <button type="button" onClick={() => setPasting(true)} className="mt-3 flex items-center gap-1.5 text-sm text-ink-2 hover:text-ink"><ClipboardPaste className="size-4" />Paste the email text</button>}
            {error && <div className="mt-3"><ErrorNote message={error} /></div>}
            <div className="mt-4 flex items-center justify-end gap-3">
              {busy && <span className="text-xs text-muted">Reading document with AI models…</span>}
              <Button variant="primary" className="h-9 px-4" disabled={!ready} busy={busy} onClick={() => void start(() => api.upload(files, email), files[0]?.name ?? "Pasted email")}>Check confirmation</Button>
            </div>
            <Samples onUse={(s) => void start(() => api.submitSample(s.id), s.title)} />
          </>
        )}
      </div>
    </div>
  );
}
