import { timingSafeEqual } from "node:crypto";

export const config = { maxDuration: 60 };

const UPSTREAM = "https://generativelanguage.googleapis.com/";
const ALLOWED_PATH = /^v1(beta)?\/models\/[\w.\-]+:(generateContent|streamGenerateContent|countTokens)$/;

/** tokenMatches — сверка заголовка x-proxy-token с PROXY_TOKEN без утечки по времени. Пустой секрет или не строка считаются отказом. */
function tokenMatches(received) {
  const expected = process.env.PROXY_TOKEN || "";
  if (!expected || typeof received !== "string") return false;
  const receivedBytes = Buffer.from(received);
  const expectedBytes = Buffer.from(expected);
  return receivedBytes.length === expectedBytes.length && timingSafeEqual(receivedBytes, expectedBytes);
}

/** handler — Vercel-прокси к Gemini: проверяет токен и путь, берёт ключ по слоту и пробрасывает ответ Google как есть. */
export default async function handler(req, res) {
  if (!tokenMatches(req.headers["x-proxy-token"])) return res.status(401).json({ error: "unauthorized" });
  if (req.method !== "POST") return res.status(405).json({ error: "method not allowed" });
  // Slot 1 is GEMINI_API_KEY, slot N is GEMINI_API_KEY_N: keys from different Google projects have separate quotas.
  const slot = String(req.headers["x-gemini-key-slot"] || "1");
  if (!/^[1-9]$/.test(slot)) return res.status(400).json({ error: "bad key slot" });
  const keyName = slot === "1" ? "GEMINI_API_KEY" : `GEMINI_API_KEY_${slot}`;
  const apiKey = process.env[keyName];
  if (!apiKey) return res.status(slot === "1" ? 500 : 501).json({ error: `${keyName} is not set` });

  const path = String(req.query.path || "");
  if (!ALLOWED_PATH.test(path)) return res.status(400).json({ error: "path is not allowed" });

  res.setHeader("cache-control", "no-store");
  res.setHeader("x-proxy-region", process.env.VERCEL_REGION || "");
  const started = Date.now();
  let upstream;
  try {
    upstream = await fetch(UPSTREAM + path, {
      method: "POST",
      headers: { "content-type": "application/json", "x-goog-api-key": apiKey },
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
