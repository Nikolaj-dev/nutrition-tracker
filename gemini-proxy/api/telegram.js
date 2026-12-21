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

function tokenMatches(received) {
  const expected = process.env.PROXY_TOKEN || "";
  if (!expected || typeof received !== "string") return false;
  const a = Buffer.from(received);
  const b = Buffer.from(expected);
  return a.length === b.length && timingSafeEqual(a, b);
}

export default async function handler(req, res) {
  if (!tokenMatches(req.headers["x-proxy-token"])) return res.status(401).json({ error: "unauthorized" });
  const bot = String(req.headers["x-telegram-token"] || "");
  if (!BOT_TOKEN.test(bot)) return res.status(400).json({ error: "bot token is missing or malformed" });

  const method = String(req.query.method || "");
  const file = String(req.query.file || "");
  let url;
  let init;
  if (method) {
    if (req.method !== "POST" || !METHODS.has(method)) return res.status(400).json({ error: "method is not allowed" });
    url = `${UPSTREAM}/bot${bot}/${method}`;
    init = { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(req.body ?? {}) };
  } else if (file) {
    if (req.method !== "GET" || !FILE_PATH.test(file)) return res.status(400).json({ error: "file path is not allowed" });
    url = `${UPSTREAM}/file/bot${bot}/${file}`;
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
