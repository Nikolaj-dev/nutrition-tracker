import { timingSafeEqual } from "node:crypto";

export const config = { maxDuration: 30 };

// Relays GET requests to Pixabay (API and image CDN) for servers where it is unreachable.
const ALLOWED_HOSTS = new Set(["pixabay.com", "cdn.pixabay.com"]);
const MAX_BYTES = 4_000_000;

function tokenMatches(received) {
  const expected = process.env.PROXY_TOKEN || "";
  if (!expected || typeof received !== "string") return false;
  const a = Buffer.from(received);
  const b = Buffer.from(expected);
  return a.length === b.length && timingSafeEqual(a, b);
}

export default async function handler(req, res) {
  if (!tokenMatches(req.headers["x-proxy-token"])) return res.status(401).json({ error: "unauthorized" });
  if (req.method !== "GET") return res.status(405).json({ error: "method not allowed" });

  let target;
  try {
    target = new URL(String(req.query.url || ""));
  } catch {
    return res.status(400).json({ error: "bad url" });
  }
  if (target.protocol !== "https:" || !ALLOWED_HOSTS.has(target.hostname) || target.port) {
    return res.status(400).json({ error: "host is not allowed" });
  }

  const stockKey = req.headers["x-stock-key"];
  if (typeof stockKey === "string" && stockKey && target.hostname === "pixabay.com" && target.pathname === "/api/") {
    target.searchParams.set("key", stockKey);
  }

  res.setHeader("cache-control", "no-store");
  let upstream;
  try {
    upstream = await fetch(target, { redirect: "error", headers: { "user-agent": "AnemoBook/1.0" } });
  } catch (error) {
    return res.status(502).json({ error: `Pixabay is unreachable: ${error?.cause?.code || error?.name || "fetch failed"}` });
  }
  const body = Buffer.from(await upstream.arrayBuffer());
  if (body.length > MAX_BYTES) return res.status(502).json({ error: "response is too large" });
  res.status(upstream.status).setHeader("content-type", upstream.headers.get("content-type") || "application/octet-stream");
  res.send(body);
}
