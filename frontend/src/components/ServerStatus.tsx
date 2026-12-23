import { useEffect, useState } from "react";
import { api, messageOf, syncNow } from "../api";
import { formatStamp } from "../format";
import { NETWORK_EVENT, networkState, syncTimes } from "../offline";
import type { ServerHealth } from "../types";

export type ServerCheck = { ok: boolean; ms: number; health: ServerHealth | null; error: string; checkedAt: string };

/** uptime — аптайм сервера человеческим языком: дни и часы, часы и минуты или только минуты. */
function uptime(seconds: number): string {
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor((seconds % 86400) / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  if (days) return `${days} д ${hours} ч`;
  if (hours) return `${hours} ч ${minutes} мин`;
  return `${minutes} мин`;
}

/** checkServer — пинг /api/health и замер отклика. Если связь есть и в очереди есть правки, сразу запускает syncNow. */
export async function checkServer(): Promise<ServerCheck> {
  const started = performance.now();
  const checkedAt = new Date().toISOString();
  try {
    const health = await api.health();
    const ms = Math.round(performance.now() - started);
    if (networkState().pending > 0) void syncNow().catch(() => undefined);
    return { ok: true, ms, health, error: "", checkedAt };
  } catch (reason) {
    return { ok: false, ms: Math.round(performance.now() - started), health: null, error: messageOf(reason, "Сервер недоступен"), checkedAt };
  }
}

/** serverHint — короткая строка в шапке панели «Сервер»: проверка, отклик или что записи копятся на телефоне. */
export function serverHint(check: ServerCheck | null, checking: boolean): string {
  if (checking && !check) return "проверяю…";
  if (!check) return "—";
  if (!check.ok) return "недоступен — записи копятся на телефоне";
  return `на связи, ${check.ms} мс` + (check.health ? ` · работает ${uptime(check.health.uptime_s)}` : "");
}

type Props = { check: ServerCheck | null; checking: boolean; onCheck: () => void };

/** ServerStatus — карточка связи с сервером в настройках: отклик, аптайм, очередь с телефона и время последней синхронизации. */
export function ServerStatus({ check, checking, onCheck }: Props) {
  const [queue, setQueue] = useState(networkState().pending);
  const times = syncTimes();

  useEffect(() => {
    /** update — офлайн-очередь изменилась: обновляем число ожидающих отправки. */
    const update = () => setQueue(networkState().pending);
    window.addEventListener(NETWORK_EVENT, update);
    return () => window.removeEventListener(NETWORK_EVENT, update);
  }, []);

  const statusTone = !check ? "off" : check.ok ? "ok" : "error";
  return (
    <>
      <div className={`source-card ${statusTone}`}>
        <div className="source-head">
          <span className="source-ico">🖥️</span>
          <span className="source-title">
            Сервер AnemoBook
            <span className="source-sub">{check ? (check.ok ? "отвечает" : check.error) : "ещё не проверяли"}</span>
          </span>
          <i className="dot big" />
        </div>
        {check?.ok && <div className="sys-row"><span>Отклик</span><span>{check.ms} мс</span></div>}
        {check?.health && <div className="sys-row"><span>Запущен</span><span>{formatStamp(check.health.started_at)}</span></div>}
        {check?.health && <div className="sys-row"><span>Работает без перерыва</span><span>{uptime(check.health.uptime_s)}</span></div>}
        <div className="sys-row"><span>Ждут отправки с телефона</span><span>{queue ? `${queue} изм.` : "нет"}</span></div>
        <div className="sys-row"><span>Последняя связь</span><span>{times.lastOnline ? formatStamp(times.lastOnline) : "—"}</span></div>
        <div className="sys-row"><span>Последняя досылка очереди</span><span>{times.lastSync ? formatStamp(times.lastSync) : "—"}</span></div>
        {check && <div className="sys-row"><span>Проверено</span><span>{formatStamp(check.checkedAt)}</span></div>}
      </div>
      <button type="button" className="btn-primary wide" disabled={checking} onClick={onCheck}>
        {checking ? "Проверяю…" : "Проверить связь с сервером"}
      </button>
      <div className="item-meta center">
        Без сервера приложение показывает последние сохранённые данные, а новые записи ждут в очереди и уходят сами, как только сервер снова ответит.
      </div>
    </>
  );
}
