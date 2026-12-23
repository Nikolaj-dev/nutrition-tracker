import { timingSafeEqual } from "node:crypto";

// getUpdates long-polls for up to 25 s, so the function needs headroom.
export const config = { maxDuration: 60 };

const UPSTREAM = "https://api.telegram.org";
const METHODS = new Set([
  "getMe",
  "getUpdates",
  "deleteWebhook",
  "setMyCommands",
  "sendMessage",
  "sendChatAction",
  "editMessageText",
  "answerCallbackQuery",
  "getFile",
]);
const BOT_TOKEN = /^\d+:[\w-]{30,}$/;
const FILE_PATH = /^[\w-]+\/[\w.-]+$/;

/** tokenMatches — сверка заголовка x-proxy-token с PROXY_TOKEN без утечки по времени. Пустой секрет или не строка считаются отказом. */
function tokenMatches(received) {
  const expected = process.env.PROXY_TOKEN || "";
  if (!expected || typeof received !== "string") return false;
  const receivedBytes = Buffer.from(received);
  const expectedBytes = Buffer.from(expected);
  return receivedBytes.length === expectedBytes.length && timingSafeEqual(receivedBytes, expectedBytes);
}

/** handler — Vercel-прокси к Telegram Bot API: POST разрешённого метода или GET файла, токен бота приходит в заголовке. */
export default async function handler(req, res) {
  if (!tokenMatches(req.headers["x-proxy-token"])) return res.status(401).json({ error: "unauthorized" });
  const botToken = String(req.headers["x-telegram-token"] || "");
  if (!BOT_TOKEN.test(botToken)) return res.status(400).json({ error: "bot token is missing or malformed" });

  const method = String(req.query.method || "");
  const file = String(req.query.file || "");
  let url;
  let init;
  if (method) {
    if (req.method !== "POST" || !METHODS.has(method)) return res.status(400).json({ error: "method is not allowed" });
    url = `${UPSTREAM}/bot${botToken}/${method}`;
    init = { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(req.body ?? {}) };
  } else if (file) {
    if (req.method !== "GET" || !FILE_PATH.test(file)) return res.status(400).json({ error: "file path is not allowed" });
    url = `${UPSTREAM}/file/bot${botToken}/${file}`;
    init = { method: "GET" };
  } else {
    return res.status(400).json({ error: "method or file is required" });
  }

  res.setHeader("cache-control", "no-store");
  let upstream;
  try {
    upstream = await fetch(url, init);
  } catch (error) {
    return res.status(502).json({ ok: false, description: `Telegram is unreachable: ${error?.cause?.code || error?.name || "fetch failed"}` });
  }
  const body = Buffer.from(await upstream.arrayBuffer());
  res.status(upstream.status).setHeader("content-type", upstream.headers.get("content-type") || "application/json");
  res.send(body);
}
