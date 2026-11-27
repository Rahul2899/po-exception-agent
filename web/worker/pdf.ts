/**
 * Lightweight zero-dependency PDF text extractor for Cloudflare Workers.
 * Decodes ASCII85 + FlateDecode (via Web Streams DecompressionStream) and extracts Tj/TJ text operators.
 * Used for deterministic quote/injection verification and offline fallback; OpenRouter file-parser / vision
 * handles arbitrary complex PDFs and scanned images.
 */

function decodeAscii85(input: string): Uint8Array {
  const cleaned = input.replace(/\s+/g, "").replace(/~>.*$/, "");
  const out: number[] = [];
  let i = 0;
  while (i < cleaned.length) {
    if (cleaned[i] === "z") {
      out.push(0, 0, 0, 0);
      i += 1;
      continue;
    }
    const group: number[] = [];
    while (group.length < 5 && i < cleaned.length) {
      const code = cleaned.charCodeAt(i++) - 33;
      if (code >= 0 && code <= 84) group.push(code);
    }
    if (group.length === 0) break;
    const pad = 5 - group.length;
    while (group.length < 5) group.push(84);
    let val = 0;
    for (const d of group) val = val * 85 + d;
    const bytes = [(val >>> 24) & 0xff, (val >>> 16) & 0xff, (val >>> 8) & 0xff, val & 0xff];
    for (let k = 0; k < 4 - pad; k++) out.push(bytes[k]);
  }
  return new Uint8Array(out);
}

async function inflateBytes(bytes: Uint8Array, format: "deflate" | "deflate-raw"): Promise<Uint8Array | null> {
  try {
    const ds = new DecompressionStream(format);
    const writer = ds.writable.getWriter();
    void writer.write(bytes as unknown as BufferSource).catch(() => {});
    void writer.close().catch(() => {});
    const reader = ds.readable.getReader();
    const parts: Uint8Array[] = [];
    let total = 0;
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      if (value) {
        parts.push(value);
        total += value.byteLength;
      }
    }
    const merged = new Uint8Array(total);
    let offset = 0;
    for (const p of parts) {
      merged.set(p, offset);
      offset += p.byteLength;
    }
    return merged;
  } catch {
    return null;
  }
}

function bytesToLatin1(bytes: Uint8Array): string {
  let s = "";
  const chunk = 8192;
  for (let i = 0; i < bytes.length; i += chunk) {
    s += String.fromCharCode(...bytes.subarray(i, i + chunk));
  }
  return s;
}

function latin1ToBytes(str: string): Uint8Array {
  const out = new Uint8Array(str.length);
  for (let i = 0; i < str.length; i++) out[i] = str.charCodeAt(i) & 0xff;
  return out;
}

function decodePdfString(raw: string): string {
  return raw
    .replace(/\\n/g, "\n")
    .replace(/\\r/g, "\r")
    .replace(/\\t/g, "\t")
    .replace(/\\\(/g, "(")
    .replace(/\\\)/g, ")")
    .replace(/\\\\/g, "\\")
    .replace(/\\([0-7]{1,3})/g, (_, oct: string) => String.fromCharCode(parseInt(oct, 8)));
}

function extractOperators(streamText: string): string[] {
  const lines: string[] = [];
  const tjRe = /\((?:\\.|[^\\()])*\)\s*(?:Tj|')|\[((?:[^[\]]|\((?:\\.|[^\\()])*\))*)\]\s*TJ/g;
  let m: RegExpExecArray | null;
  while ((m = tjRe.exec(streamText)) !== null) {
    const src = m[1] ?? m[0];
    const strRe = /\(((?:\\.|[^\\()])*)\)/g;
    let sm: RegExpExecArray | null;
    let line = "";
    while ((sm = strRe.exec(src)) !== null) {
      line += decodePdfString(sm[1]);
    }
    if (line.trim()) lines.push(line.trim());
  }
  return lines;
}

/** Extract readable text from digital PDFs (supports plain, FlateDecode, and ASCII85+FlateDecode). */
export async function extractPdfText(pdfBytes: Uint8Array): Promise<string> {
  const latin = bytesToLatin1(pdfBytes);
  const streamRe = /stream\r?\n([\s\S]*?)\r?\n?endstream/g;
  const lines: string[] = [];
  let m: RegExpExecArray | null;

  while ((m = streamRe.exec(latin)) !== null) {
    const before = latin.slice(Math.max(0, m.index - 500), m.index);
    const dictStart = before.lastIndexOf("<<");
    const dict = dictStart >= 0 ? before.slice(dictStart) : before;
    const bodyStr = m[1];
    if (/\/Subtype\s*\/Image\b/.test(dict)) continue;

    let bytes = /\/ASCII85Decode\b/.test(dict) ? decodeAscii85(bodyStr) : latin1ToBytes(bodyStr);
    if (/\/FlateDecode\b/.test(dict)) {
      const inflated = (await inflateBytes(bytes, "deflate")) ?? (await inflateBytes(bytes, "deflate-raw"));
      if (inflated) bytes = inflated;
    }
    const decoded = bytesToLatin1(bytes);
    lines.push(...extractOperators(decoded));
  }
  return lines.join("\n");
}

/**
 * Extract embedded JPEG images (/DCTDecode, with or without /ASCII85Decode) from scanned PDFs
 * so Cloudflare Workers can OCR scanned PDFs via Vision without a native PDF rasterizer.
 */
export function extractPdfJpegs(pdfBytes: Uint8Array): Uint8Array[] {
  const latin = bytesToLatin1(pdfBytes);
  const streamRe = /stream\r?\n([\s\S]*?)\r?\n?endstream/g;
  const images: Uint8Array[] = [];
  let m: RegExpExecArray | null;

  while ((m = streamRe.exec(latin)) !== null) {
    const before = latin.slice(Math.max(0, m.index - 600), m.index);
    const dictStart = before.lastIndexOf("<<");
    const dict = dictStart >= 0 ? before.slice(dictStart) : before;
    if (!/\/DCTDecode\b/.test(dict)) continue;

    const bytes = /\/ASCII85Decode\b/.test(dict) ? decodeAscii85(m[1]) : latin1ToBytes(m[1]);
    // Verify JPEG SOI marker (0xFF 0xD8 0xFF)
    if (bytes.length > 100 && bytes[0] === 0xff && bytes[1] === 0xd8 && bytes[2] === 0xff) {
      images.push(bytes);
      if (images.length >= 3) break;
    }
  }
  return images;
}

export function bytesToBase64(bytes: Uint8Array): string {
  let bin = "";
  const chunk = 8192;
  for (let i = 0; i < bytes.length; i += chunk) {
    bin += String.fromCharCode(...bytes.subarray(i, i + chunk));
  }
  return btoa(bin);
}

export function base64ToBytes(b64: string): Uint8Array {
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}
