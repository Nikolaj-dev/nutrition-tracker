import { timingSafeEqual } from "node:crypto";

export const config = { maxDuration: 60 };

const UPSTREAM = "https://generativelanguage.googleapis.com/";
const ALLOWED_PATH = /^v1(beta)?\/models\/[\w.\-]+:(generateContent|streamGenerateContent|countTokens)$/;

function tokenMatches(received) {
  const expected = process.env.PROXY_TOKEN || "";
  if (!expected || typeof received !== "string") return false;
  const a = Buffer.from(received);
  const b = Buffer.from(expected);
  return a.length === b.length && timingSafeEqual(a, b);
}

export default async function handler(req, res) {
  if (!tokenMatches(req.headers["x-proxy-token"])) return res.status(401).json({ error: "unauthorized" });
  if (req.method !== "POST") return res.status(405).json({ error: "method not allowed" });
  if (!process.env.GEMINI_API_KEY) return res.status(500).json({ error: "GEMINI_API_KEY is not set" });

  const path = String(req.query.path || "");
  if (!ALLOWED_PATH.test(path)) return res.status(400).json({ error: "path is not allowed" });

  res.setHeader("cache-control", "no-store");
  res.setHeader("x-proxy-region", process.env.VERCEL_REGION || "");
  const started = Date.now();
  let upstream;
  try {
    upstream = await fetch(UPSTREAM + path, {
      method: "POST",
      headers: { "content-type": "application/json", "x-goog-api-key": process.env.GEMINI_API_KEY },
      body: JSON.stringify(req.body ?? {}),
    });
  } catch (error) {
    res.setHeader("x-proxy-upstream-ms", String(Date.now() - started));
    return res.status(502).json({ error: `Gemini is unreachable: ${error?.cause?.code || error?.name || "fetch failed"}` });
  }
  const body = Buffer.from(await upstream.arrayBuffer());
  res.setHeader("x-proxy-upstream-ms", String(Date.now() - started));
  res.status(upstream.status).setHeader("content-type", upstream.headers.get("content-type") || "application/json");
  res.send(body);
}
