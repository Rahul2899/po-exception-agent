import type { WorkerEnv } from "./types";

export const CLIENT_HEADER = "x-plumbline-client";

const CSP = [
  "default-src 'self'",
  "script-src 'self'",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "media-src 'self' blob:",
  "font-src 'self' data:",
  "connect-src 'self'",
  "frame-src 'self' blob:",
  "object-src 'self'",
  "base-uri 'self'",
  "form-action 'self'",
  "frame-ancestors 'self'",
].join("; ");

/** Attach strict production security headers and request correlation ID to every response. */
export function withSecurityHeaders(
  response: Response,
  requestId: string,
  extraHeaders?: Record<string, string>,
): Response {
  const headers = new Headers(response.headers);
  headers.set("X-Request-Id", requestId);
  headers.set("X-Content-Type-Options", "nosniff");
  headers.set("X-Frame-Options", "SAMEORIGIN");
  headers.set("Referrer-Policy", "strict-origin-when-cross-origin");
  headers.set("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()");
  headers.set("Cross-Origin-Opener-Policy", "same-origin");
  headers.set("Content-Security-Policy", CSP);
  headers.set("Strict-Transport-Security", "max-age=31536000; includeSubDomains");
  if (extraHeaders) {
    for (const [k, v] of Object.entries(extraHeaders)) headers.set(k, v);
  }
  return new Response(response.body, {
    status: response.status,
    statusText: response.statusText,
    headers,
  });
}

/** Build a JSON response with security headers, no-store caching, and correlation ID. */
export function jsonResponse(
  data: unknown,
  requestId: string,
  status = 200,
  extraHeaders?: Record<string, string>,
): Response {
  const res = new Response(JSON.stringify(data), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
    },
  });
  return withSecurityHeaders(res, requestId, extraHeaders);
}

/** Extract caller IP from Cloudflare headers without trusting spoofable X-Forwarded-For. */
export function clientIp(request: Request): string {
  return request.headers.get("CF-Connecting-IP") ?? "127.0.0.1";
}

/**
 * Enforce CSRF defense on state-changing routes:
 * 1) Require custom X-Plumbline-Client header (blocks simple cross-site HTML forms).
 * 2) If Origin or Sec-Fetch-Site is present, require same-origin match.
 */
export function checkCsrfAndOrigin(request: Request): string | null {
  if (!request.headers.get(CLIENT_HEADER)) {
    return "Requests that change data must include the X-Plumbline-Client header.";
  }
  const fetchSite = request.headers.get("Sec-Fetch-Site");
  if (fetchSite && fetchSite !== "same-origin" && fetchSite !== "none") {
    return "Cross-site state-changing requests are not allowed.";
  }
  const origin = request.headers.get("Origin");
  if (origin) {
    const expected = new URL(request.url).origin;
    if (origin !== expected) {
      return "Origin mismatch on state-changing request.";
    }
  }
  return null;
}

export type RateBucket = "api" | "write" | "upload";

/** Apply native Cloudflare Workers Rate Limiting binding per IP and endpoint tier. */
export async function checkRateLimit(
  env: WorkerEnv,
  request: Request,
  bucket: RateBucket,
  requestId: string,
): Promise<Response | null> {
  const limiter =
    bucket === "upload" ? env.RL_UPLOAD : bucket === "write" ? env.RL_WRITE : env.RL_API;
  if (!limiter || typeof limiter.limit !== "function") return null;
  const key = `${bucket}:${clientIp(request)}`;
  const outcome = await limiter.limit({ key });
  if (outcome.success) return null;
  return jsonResponse(
    {
      detail:
        bucket === "upload"
          ? "Too many documents checked in a minute. Wait a moment and try again."
          : "Too many requests. Wait a moment and try again.",
      request_id: requestId,
    },
    requestId,
    429,
    { "Retry-After": "60" },
  );
}

/** Emit one structured JSON log line per API request (never logs secrets or document text). */
export function logApiRequest(entry: {
  request_id: string;
  method: string;
  path: string;
  status: number;
  ms: number;
  sid_prefix: string;
  rate_limited?: boolean;
}): void {
  console.log(JSON.stringify({ event: "api_request", ...entry }));
}
