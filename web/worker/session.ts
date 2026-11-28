import type { WorkerEnv } from "./types";

const COOKIE_NAME = "plumbline_sid";
const SID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const SESSION_TTL_SECONDS = 60 * 60 * 24;

function toBase64Url(bytes: Uint8Array): string {
  let bin = "";
  for (const b of bytes) bin += String.fromCharCode(b);
  return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function fromBase64Url(input: string): Uint8Array | null {
  try {
    const padded = input.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - (input.length % 4)) % 4);
    const bin = atob(padded);
    const out = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out;
  } catch {
    return null;
  }
}

async function importHmacKey(secret: string): Promise<CryptoKey> {
  return crypto.subtle.importKey(
    "raw",
    new TextEncoder().encode(secret),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign", "verify"],
  );
}

function signingSecret(env: WorkerEnv): string {
  // Production uses encrypted Worker secret SESSION_SECRET; local dev falls back to an ephemeral dev key.
  return env.SESSION_SECRET || "local-dev-plumbline-session-secret-not-for-prod";
}

export async function signSessionId(sid: string, secret: string): Promise<string> {
  const key = await importHmacKey(secret);
  const sig = await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(sid));
  return `${sid}.${toBase64Url(new Uint8Array(sig))}`;
}

/** Verify HMAC-SHA256 session token using constant-time Web Crypto verify. */
export async function verifySessionToken(token: string, secret: string): Promise<string | null> {
  const dot = token.indexOf(".");
  if (dot <= 0) return null;
  const sid = token.slice(0, dot);
  const sigPart = token.slice(dot + 1);
  if (!SID_RE.test(sid) || !sigPart) return null;
  const sigBytes = fromBase64Url(sigPart);
  if (!sigBytes) return null;
  const key = await importHmacKey(secret);
  const ok = await crypto.subtle.verify("HMAC", key, sigBytes, new TextEncoder().encode(sid));
  return ok ? sid : null;
}

function readCookie(header: string | null, name: string): string | null {
  if (!header) return null;
  for (const part of header.split(";")) {
    const idx = part.indexOf("=");
    if (idx < 0) continue;
    if (part.slice(0, idx).trim() === name) return part.slice(idx + 1).trim();
  }
  return null;
}

export interface SessionContext {
  sid: string;
  setCookieHeader: string | null;
}

/**
 * Resolve or mint an isolated per-visitor signed session cookie.
 * Keeps every visitor's approvals, custom POs, and uploads completely isolated in D1.
 */
export async function resolveSession(
  request: Request,
  env: WorkerEnv,
  ctx: ExecutionContext,
): Promise<SessionContext> {
  const secret = signingSecret(env);
  const raw = readCookie(request.headers.get("Cookie"), COOKIE_NAME);
  const verified = raw ? await verifySessionToken(raw, secret) : null;
  const readOnly = request.method === "GET" || request.method === "HEAD";
  if (verified && readOnly) return { sid: verified, setCookieHeader: null };

  const now = new Date().toISOString();

  if (verified) {
    // The session row must exist before a mutation writes its foreign keys.
    await env.DB.prepare(
      "INSERT INTO sessions (sid, created_at, last_seen_at, feed_running) VALUES (?, ?, ?, 0) " +
        "ON CONFLICT(sid) DO UPDATE SET last_seen_at = excluded.last_seen_at",
    ).bind(verified, now, now).run();
    return { sid: verified, setCookieHeader: null };
  }

  const sid = crypto.randomUUID();
  const signed = await signSessionId(sid, secret);
  const secure = new URL(request.url).protocol === "https:" ? "; Secure" : "";
  const setCookieHeader = `${COOKIE_NAME}=${signed}; Path=/; HttpOnly; SameSite=Lax; Max-Age=${SESSION_TTL_SECONDS}${secure}`;

  // Ensure row exists immediately so first write in this request satisfies FK constraints.
  await env.DB.prepare(
    "INSERT OR IGNORE INTO sessions (sid, created_at, last_seen_at, feed_running) VALUES (?, ?, ?, 0)",
  )
    .bind(sid, now, now)
    .run();

  // Background prune of expired visitor sessions (> 24h old) to keep Free D1 clean.
  const cutoff = new Date(Date.now() - SESSION_TTL_SECONDS * 1000).toISOString();
  ctx.waitUntil(
    env.DB.prepare("DELETE FROM sessions WHERE last_seen_at < ?").bind(cutoff).run().catch(() => {}),
  );

  return { sid, setCookieHeader };
}
