import {
  SEED,
  buildCounts,
  buildOverview,
  createOrderDetail,
  filterSummaries,
  getDocument,
  getFile,
  getOrder,
  listDocuments,
  listOrders,
  logAudit,
  resetSession,
  saveDocument,
  saveFile,
  saveOrder,
  searchAll,
  toOrderSummary,
} from "./db";
import { evaluateConfirmation, restampDocument, toSummary, type BinaryAttachment } from "./engine";
import { base64ToBytes, bytesToBase64, extractPdfJpegs, extractPdfText } from "./pdf";
import {
  checkCsrfAndOrigin,
  checkRateLimit,
  jsonResponse,
  logApiRequest,
  withSecurityHeaders,
  type RateBucket,
} from "./security";
import { resolveSession } from "./session";
import type { CreateOrderRequest, DocumentDetail, WorkerEnv } from "./types";

const PO_RE = /^\d{6,12}$/;
const MAX_UPLOAD_BYTES = 2 * 1024 * 1024;
const FEED_CAP = 50; // demo-feed documents per visitor
const ALLOWED_EXT = new Set([".txt", ".eml", ".pdf", ".png", ".jpg", ".jpeg"]);

const ALLOWED_ACTIONS: Record<string, Set<string>> = {
  approve: new Set(["needs_review", "waiting_supplier"]),
  accept: new Set(["needs_review", "waiting_supplier"]),
  reject: new Set(["needs_review", "waiting_supplier", "posted", "approved"]),
  ask_supplier: new Set(["needs_review"]),
  reopen: new Set(["posted", "approved", "rejected", "waiting_supplier"]),
};

function rateBucket(method: string, path: string): RateBucket {
  if (method === "POST" && path === "/api/documents") return "upload";
  if (method !== "GET" && method !== "HEAD") return "write";
  return "api";
}

async function handleApi(
  request: Request,
  env: WorkerEnv,
  ctx: ExecutionContext,
  requestId: string,
): Promise<Response> {
  const started = Date.now();
  const url = new URL(request.url);
  const path = url.pathname;
  const method = request.method;

  // 1. CSRF & same-origin enforcement on all mutating methods
  if (method !== "GET" && method !== "HEAD") {
    const csrfError = checkCsrfAndOrigin(request);
    if (csrfError) {
      logApiRequest({ request_id: requestId, method, path, status: 403, ms: Date.now() - started, sid_prefix: "none" });
      return jsonResponse({ detail: csrfError, request_id: requestId }, requestId, 403);
    }
  }

  // 2. Native Cloudflare Rate Limiting per IP and endpoint tier
  const limited = await checkRateLimit(env, request, rateBucket(method, path), requestId);
  if (limited) {
    logApiRequest({ request_id: requestId, method, path, status: 429, ms: Date.now() - started, sid_prefix: "rate", rate_limited: true });
    return limited;
  }

  // 3. Per-visitor signed session cookie (isolates every visitor's inbox & ERP in D1)
  const session = await resolveSession(request, env, ctx);
  const cookieHeader = session.setCookieHeader ? { "Set-Cookie": session.setCookieHeader } : undefined;
  const reply = (data: unknown, status = 200) => jsonResponse(data, requestId, status, cookieHeader);

  let response: Response;
  try {
    response = await routeApi(method, path, url, request, env, session.sid, requestId, reply, cookieHeader);
  } catch (err) {
    const message = err instanceof Error ? err.message : "Unexpected server error.";
    console.error(JSON.stringify({ event: "api_error", request_id: requestId, path, error: message }));
    response = jsonResponse({ detail: "The request could not be completed.", request_id: requestId }, requestId, 500, cookieHeader);
  }

  logApiRequest({
    request_id: requestId,
    method,
    path,
    status: response.status,
    ms: Date.now() - started,
    sid_prefix: session.sid.slice(0, 8),
  });
  return response;
}

async function routeApi(
  method: string,
  path: string,
  url: URL,
  request: Request,
  env: WorkerEnv,
  sid: string,
  requestId: string,
  reply: (data: unknown, status?: number) => Response,
  cookieHeader?: Record<string, string>,
): Promise<Response> {
  // ---- Health / Status / Overview / Feed / SSE ----
  if (method === "GET" && path === "/api/status") {
    const docs = await listDocuments(env, sid);
    return reply({
      reader: env.OPENROUTER_API_KEY ? "OpenRouter AI + deterministic rules" : "Deterministic rules",
      model_ready: Boolean(env.OPENROUTER_API_KEY),
      documents: docs.length,
      version: SEED.version,
      gate: 0.9,
    });
  }

  if (method === "GET" && path === "/api/overview") {
    return reply(await buildOverview(env, sid));
  }

  if (method === "POST" && path === "/api/feed") {
    const body = (await request.json().catch(() => null)) as { running?: boolean } | null;
    const running = Boolean(body?.running);
    await env.DB.prepare("UPDATE sessions SET feed_running = ? WHERE sid = ?")
      .bind(running ? 1 : 0, sid)
      .run();
    return reply({ running, interval_s: 20 });
  }

  if (method === "POST" && path === "/api/feed/tick") {
    const sess = await env.DB.prepare("SELECT feed_running FROM sessions WHERE sid = ?")
      .bind(sid)
      .first<{ feed_running: number }>();
    if (!sess?.feed_running) return reply({ running: false, document: null });
    const docs = await listDocuments(env, sid);
    const feedCount = docs.filter((d) => d.source === "feed").length;
    if (feedCount >= FEED_CAP) {
      // Cap per visitor: an open tab must not grow the session (and D1 writes) without end.
      await env.DB.prepare("UPDATE sessions SET feed_running = 0 WHERE sid = ?").bind(sid).run();
      return reply({ running: false, document: null, capped: FEED_CAP });
    }
    const entry = SEED.samples[feedCount % SEED.samples.length];
    const now = new Date().toISOString();
    const docId = `feed_${crypto.randomUUID().replace(/-/g, "").slice(0, 14)}`;
    const copy = restampDocument(entry.result, docId, "feed", now);
    await saveDocument(env, sid, copy);
    await logAudit(env, sid, "agent", "feed_arrival", copy.po_number, docId, entry.meta.title);
    return reply({ running: true, document: toSummary(copy) });
  }

  if (method === "GET" && path === "/api/events") {
    // Edge-friendly SSE greeting that cleanly confirms connectivity without holding idle Worker CPU.
    return withSecurityHeaders(
      new Response(": connected\nretry: 15000\n\n", {
        status: 200,
        headers: {
          "Content-Type": "text/event-stream; charset=utf-8",
          "Cache-Control": "no-cache, no-store",
        },
      }),
      requestId,
      cookieHeader,
    );
  }

  // ---- Documents ----
  if (method === "GET" && path === "/api/documents") {
    const docs = await listDocuments(env, sid);
    const status = url.searchParams.get("status");
    const q = url.searchParams.get("q");
    const limit = Math.min(500, Math.max(1, Number(url.searchParams.get("limit") ?? 100) || 100));
    return reply({
      ...filterSummaries(docs, status, q, limit),
      counts: buildCounts(docs),
    });
  }

  if (method === "POST" && path === "/api/documents") {
    const ct = request.headers.get("Content-Type") ?? "";
    let emailText = "";
    let filename: string | null = null;
    let storedFile: { filename: string; contentType: string; base64: string } | null = null;
    let modelAttachment: BinaryAttachment | null = null;
    const pageImages: Array<{ contentType: string; base64: string }> = [];
    let isScanned = false;

    if (ct.includes("multipart/form-data")) {
      const form = await request.formData();
      emailText = String(form.get("email_text") ?? "").trim();
      const files = form.getAll("files[]").filter((v): v is File => v instanceof File);
      let totalBytes = new TextEncoder().encode(emailText).byteLength;
      for (const f of files) {
        totalBytes += f.size;
        if (totalBytes > MAX_UPLOAD_BYTES) {
          return reply({ detail: "These files are too large for one upload. Try fewer or smaller files." }, 413);
        }
        const dot = f.name.lastIndexOf(".");
        const ext = dot >= 0 ? f.name.slice(dot).toLowerCase() : "";
        if (!ALLOWED_EXT.has(ext)) {
          return reply({ detail: "That file type cannot be read. Use PDF, PNG, JPG, .eml or .txt." }, 415);
        }
        filename = filename ?? f.name;
        if (ext === ".txt" || ext === ".eml") {
          const text = await f.text();
          emailText = emailText ? `${emailText}\n\n${text}` : text;
        } else if (ext === ".pdf") {
          const bytes = new Uint8Array(await f.arrayBuffer());
          const pdfB64 = bytesToBase64(bytes);
          if (!storedFile) storedFile = { filename: f.name, contentType: "application/pdf", base64: pdfB64 };
          const pdfText = await extractPdfText(bytes);
          if (pdfText.trim().length >= 40) {
            emailText = emailText ? `${emailText}\n\n--- PDF: ${f.name} ---\n${pdfText}` : pdfText;
            if (!modelAttachment) {
              modelAttachment = { filename: f.name, contentType: "application/pdf", base64: pdfB64, kind: "pdf" };
            }
          } else {
            // Scanned PDF (no selectable text layer): extract embedded JPEG scan pages for Vision OCR!
            const jpegs = extractPdfJpegs(bytes);
            if (jpegs.length > 0) {
              isScanned = true;
              for (const jpg of jpegs) {
                pageImages.push({ contentType: "image/jpeg", base64: bytesToBase64(jpg) });
              }
              if (!modelAttachment) {
                modelAttachment = {
                  filename: f.name,
                  contentType: "image/jpeg",
                  base64: pageImages[0].base64,
                  kind: "image",
                };
              }
            } else if (!modelAttachment) {
              modelAttachment = { filename: f.name, contentType: "application/pdf", base64: pdfB64, kind: "pdf" };
            }
          }
        } else {
          const bytes = new Uint8Array(await f.arrayBuffer());
          const imgType = f.type || (ext === ".png" ? "image/png" : "image/jpeg");
          const imgB64 = bytesToBase64(bytes);
          isScanned = true;
          pageImages.push({ contentType: imgType, base64: imgB64 });
          if (!storedFile) storedFile = { filename: f.name, contentType: imgType, base64: imgB64 };
          if (!modelAttachment) {
            modelAttachment = { filename: f.name, contentType: imgType, base64: imgB64, kind: "image" };
          }
        }
      }
    } else {
      const body = (await request.json().catch(() => null)) as { email_text?: string } | null;
      emailText = String(body?.email_text ?? "").trim();
    }

    if (!emailText && !modelAttachment) {
      return reply({ detail: "Please upload a PDF, image, or supplier email confirmation." }, 400);
    }
    if (emailText.length > 200_000) {
      return reply({ detail: "Email text exceeds the 200 KB upload cap." }, 413);
    }

    const docId = `cf_${crypto.randomUUID().replace(/-/g, "").slice(0, 16)}`;
    const result = await evaluateConfirmation({
      docId,
      emailText,
      filename,
      source: "upload",
      lookupOrder: (po) => getOrder(env, sid, po),
      attachment: modelAttachment,
      env,
    });
    if (storedFile) {
      await saveFile(env, sid, docId, storedFile.filename, storedFile.contentType, storedFile.base64);
      result.doc.attachment_url = `/api/documents/${encodeURIComponent(docId)}/file`;
    }
    if (pageImages.length > 0) {
      for (let i = 0; i < pageImages.length; i++) {
        await saveFile(env, sid, `${docId}:page:${i + 1}`, `page-${i + 1}.jpg`, pageImages[i].contentType, pageImages[i].base64);
      }
      result.doc.pages = pageImages.map((_, i) => ({
        page: i + 1,
        image_url: `/api/documents/${encodeURIComponent(docId)}/pages/${i + 1}.png`,
        width: 1000,
        height: 1400,
        boxes: [],
      }));
    }
    if (isScanned && !result.doc.flags.includes("scanned")) {
      result.doc.flags.push("scanned");
    }
    if (!result.doc.email_text.trim() && storedFile) {
      result.doc.email_text = `(Uploaded file: ${storedFile.filename})`;
    }
    await saveDocument(env, sid, result.doc);
    if (result.updatedOrder) await saveOrder(env, sid, result.updatedOrder);
    await logAudit(env, sid, "visitor", "upload", result.doc.po_number, docId, result.doc.title);
    return reply({ id: docId }, 202);
  }

  // Document sub-routes
  const docMatch = /^\/api\/documents\/([^/]+)(?:\/(events|actions|link|file|pages\/(\d+)\.png))?$/.exec(path);
  if (docMatch) {
    const docId = decodeURIComponent(docMatch[1]);
    const sub = docMatch[2];

    if (method === "GET" && !sub) {
      const doc = await getDocument(env, sid, docId);
      return doc ? reply(doc) : reply({ detail: "There is no such document." }, 404);
    }

    if (method === "GET" && sub === "file") {
      const file = await getFile(env, sid, docId);
      if (!file) return reply({ detail: "There is no file attached to this document." }, 404);
      const safeName = file.filename.replace(/["\\\r\n]/g, "_");
      return withSecurityHeaders(
        new Response(base64ToBytes(file.body_b64) as unknown as BodyInit, {
          status: 200,
          headers: {
            "Content-Type": file.content_type,
            "Content-Disposition": `inline; filename="${safeName}"`,
            "Cache-Control": "private, no-store",
          },
        }),
        requestId,
        cookieHeader,
      );
    }

    if (method === "GET" && sub?.startsWith("pages/") && docMatch[3]) {
      const pageFile = await getFile(env, sid, `${docId}:page:${docMatch[3]}`);
      if (!pageFile) return reply({ detail: "Page image not found." }, 404);
      return withSecurityHeaders(
        new Response(base64ToBytes(pageFile.body_b64) as unknown as BodyInit, {
          status: 200,
          headers: {
            "Content-Type": pageFile.content_type,
            "Cache-Control": "private, no-store",
          },
        }),
        requestId,
        cookieHeader,
      );
    }

    if (method === "GET" && sub === "events") {
      const doc = await getDocument(env, sid, docId);
      if (!doc) return reply({ detail: "There is no such document." }, 404);
      const lines =
        [
          ...doc.stages.map((st) => `event: stage\ndata: ${JSON.stringify(st)}\n`),
          `event: done\ndata: ${JSON.stringify(toSummary(doc))}\n`,
        ].join("\n") + "\n";
      return withSecurityHeaders(
        new Response(lines, {
          status: 200,
          headers: {
            "Content-Type": "text/event-stream; charset=utf-8",
            "Cache-Control": "no-cache, no-store",
          },
        }),
        requestId,
        cookieHeader,
      );
    }

    if (method === "POST" && sub === "actions") {
      const doc = await getDocument(env, sid, docId);
      if (!doc) return reply({ detail: "There is no such document." }, 404);
      const body = (await request.json().catch(() => null)) as {
        action?: string;
        note?: string;
        email?: { subject: string; body: string };
      } | null;
      const action = body?.action ?? "";
      const allowed = ALLOWED_ACTIONS[action];
      if (!allowed) return reply({ detail: "Unknown action." }, 400);
      if (!allowed.has(doc.status)) {
        return reply({ detail: `A document that is ${doc.status.replace("_", " ")} cannot be changed that way.` }, 409);
      }

      const now = new Date().toISOString();
      const noteText = body?.note?.trim() ? ` Note: ${body.note.trim()}` : "";
      const next: DocumentDetail = { ...doc, activity: [...doc.activity] };

      if (action === "approve" || action === "accept") {
        next.status = "approved";
        next.handled_by = "person";
        next.erp = { booked_at: now, lines: next.lines.length };
        next.activity.push({ at: now, who: "buyer", text: `Approved and booked to ERP.${noteText}` });
      } else if (action === "reject") {
        const hadErp = Boolean(next.erp);
        next.status = "rejected";
        next.handled_by = "person";
        next.erp = null;
        next.activity.push({
          at: now,
          who: "buyer",
          text: `Rejected the confirmation.${hadErp ? " The ERP booking was undone." : ""}${noteText}`,
        });
      } else if (action === "reopen") {
        const hadErp = Boolean(next.erp);
        next.status = "needs_review";
        next.handled_by = null;
        next.erp = null;
        next.activity.push({
          at: now,
          who: "buyer",
          text: `Reopened.${hadErp ? " The ERP booking was undone." : ""}${noteText}`,
        });
      } else if (action === "ask_supplier") {
        const subject = body?.email?.subject || next.draft_email?.subject || `Order ${next.po_number ?? ""}`;
        const emailBody = body?.email?.body || next.draft_email?.body || "";
        next.status = "waiting_supplier";
        next.handled_by = "person";
        next.outbox = { sent_at: now, to: next.draft_email?.to ?? "supplier@example.com", subject, body: emailBody };
        next.draft_email = { ...next.outbox };
        next.activity.push({ at: now, who: "buyer", text: `Asked the supplier: ${subject} (sent to the outbox).${noteText}` });
      }

      await saveDocument(env, sid, next);
      await logAudit(env, sid, "buyer", action, next.po_number, docId, noteText || action);
      return reply(next);
    }

    if (method === "POST" && sub === "link") {
      const doc = await getDocument(env, sid, docId);
      if (!doc) return reply({ detail: "There is no such document." }, 404);
      const body = (await request.json().catch(() => null)) as { po_number?: string } | null;
      const num = String(body?.po_number ?? "").trim();
      if (!PO_RE.test(num)) return reply({ detail: "Enter an order number of 6 to 12 digits." }, 400);
      const order = await getOrder(env, sid, num);
      if (!order) return reply({ detail: `Order ${num} is not in the system.` }, 404);

      const pageOne = await getFile(env, sid, `${docId}:page:1`);
      const origFile = await getFile(env, sid, docId);
      const linkAttachment: BinaryAttachment | null = pageOne
        ? { filename: doc.filename ?? "page-1.jpg", contentType: pageOne.content_type, base64: pageOne.body_b64, kind: "image" }
        : origFile
          ? {
              filename: origFile.filename,
              contentType: origFile.content_type,
              base64: origFile.body_b64,
              kind: origFile.content_type === "application/pdf" ? "pdf" : "image",
            }
          : null;

      const evaluated = await evaluateConfirmation({
        docId: doc.id,
        emailText: doc.email_text,
        filename: doc.filename,
        source: doc.source,
        lookupOrder: (po) => getOrder(env, sid, po),
        forcedOrder: order,
        attachment: linkAttachment,
        env,
      });
      evaluated.doc.pages = doc.pages;
      evaluated.doc.attachment_url = doc.attachment_url;
      await saveDocument(env, sid, evaluated.doc);
      if (evaluated.updatedOrder) await saveOrder(env, sid, evaluated.updatedOrder);
      await logAudit(env, sid, "buyer", "link", num, docId, `Linked to PO ${num}`);
      return reply(evaluated.doc);
    }
  }

  // ---- Orders ----
  if (method === "GET" && path === "/api/orders") {
    const orders = await listOrders(env, sid);
    const q = (url.searchParams.get("q") ?? "").trim().toLowerCase();
    const status = url.searchParams.get("status");
    const items = orders
      .map(toOrderSummary)
      .filter((o) => (!q || o.po_number.includes(q) || o.supplier.toLowerCase().includes(q)) && (!status || o.status === status));
    return reply({ items, total: items.length });
  }

  if (method === "POST" && path === "/api/orders") {
    const body = (await request.json().catch(() => null)) as CreateOrderRequest | null;
    if (!body || !PO_RE.test(String(body.po_number ?? "").trim())) {
      return reply({ detail: "Enter an order number of 6 to 12 digits." }, 400);
    }
    if (!body.supplier_name || body.supplier_name.trim().length < 2 || !Array.isArray(body.lines) || body.lines.length === 0) {
      return reply({ detail: "Order must include a supplier name and at least one item line." }, 400);
    }
    const num = body.po_number.trim();
    if (await getOrder(env, sid, num)) {
      return reply({ detail: `Order ${num} already exists.` }, 409);
    }
    const detail = createOrderDetail(body);
    await saveOrder(env, sid, detail);
    await logAudit(env, sid, "buyer", "create_order", num, null, `Created PO ${num} (${detail.supplier})`);
    return reply(detail, 201);
  }

  const orderMatch = /^\/api\/orders\/([^/]+)$/.exec(path);
  if (method === "GET" && orderMatch) {
    const po = decodeURIComponent(orderMatch[1]);
    if (!PO_RE.test(po)) return reply({ detail: "There is no such order." }, 404);
    const found = await getOrder(env, sid, po);
    return found ? reply(found) : reply({ detail: "There is no such order." }, 404);
  }

  // ---- Search ----
  if (method === "GET" && path === "/api/search") {
    const q = (url.searchParams.get("q") ?? "").slice(0, 200);
    return reply({ hits: await searchAll(env, sid, q) });
  }

  // ---- Samples ----
  if (method === "GET" && path === "/api/samples") {
    return reply(SEED.samples.map((s) => s.meta));
  }

  const sampleSubmit = /^\/api\/samples\/([^/]+)\/submit$/.exec(path);
  if (method === "POST" && sampleSubmit) {
    const sampleId = decodeURIComponent(sampleSubmit[1]);
    const entry = SEED.samples.find((s) => s.meta.id === sampleId);
    if (!entry) return reply({ detail: "There is no such sample." }, 404);
    const now = new Date().toISOString();
    const docId = `smp_${crypto.randomUUID().replace(/-/g, "").slice(0, 14)}`;
    const copy = restampDocument(entry.result, docId, "sample", now);
    await saveDocument(env, sid, copy);
    await logAudit(env, sid, "visitor", "sample_submit", copy.po_number, docId, entry.meta.title);
    return reply({ id: docId }, 202);
  }

  // ---- Quality & Reports ----
  if (method === "GET" && path === "/api/quality") {
    return reply(SEED.quality);
  }

  if (method === "GET" && path === "/api/quality/report") {
    return withSecurityHeaders(
      new Response(SEED.eval_report_md, { status: 200, headers: { "Content-Type": "text/markdown; charset=utf-8" } }),
      requestId,
      cookieHeader,
    );
  }

  if (method === "GET" && path === "/api/quality/unseen-report") {
    return withSecurityHeaders(
      new Response(SEED.unseen_report_md, { status: 200, headers: { "Content-Type": "text/markdown; charset=utf-8" } }),
      requestId,
      cookieHeader,
    );
  }

  // ---- Per-visitor Reset ----
  if (method === "POST" && path === "/api/admin/reset") {
    const count = await resetSession(env, sid);
    return reply({ documents: count });
  }

  return reply({ detail: "Not found." }, 404);
}

export default {
  async fetch(request: Request, env: WorkerEnv, ctx: ExecutionContext): Promise<Response> {
    const requestId = crypto.randomUUID();
    const url = new URL(request.url);

    if (url.pathname.startsWith("/api/")) {
      return handleApi(request, env, ctx, requestId);
    }

    // Serve static assets (SPA, video, PDFs, page PNGs) with strict security headers & X-Request-Id
    const assetResponse = await env.ASSETS.fetch(request);
    return withSecurityHeaders(assetResponse, requestId);
  },
} satisfies ExportedHandler<WorkerEnv>;
