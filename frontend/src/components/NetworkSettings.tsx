import { useState } from "react";
import { api, messageOf } from "../api";
import type { NetworkState, ServiceCheck } from "../types";

type Props = { net: NetworkState | null; setNet: (net: NetworkState) => void; toast: (message: string) => void; onChanged: () => void };

/** health — класс строки сервиса: выключен, работает или не отвечает. */
function health(check: ServiceCheck): string {
  return check.ok === null ? "off" : check.ok ? "ok" : "error";
}

/** networkHint — подпись панели «Сеть»: включён ли прокси Vercel. */
export function networkHint(net: NetworkState | null): string {
  if (!net) return "—";
  return net.use_proxy ? "прокси Vercel включён" : "напрямую, без прокси";
}

/** servicesHint — сводка проверки внешних сервисов для шапки панели. Перечисляет неотвечающих и сколько выключено. */
export function servicesHint(services: ServiceCheck[] | null, checking: boolean): string {
  if (checking && !services) return "проверяю…";
  if (!services) return "не проверялись";
  const used = services.filter((item) => item.ok !== null);
  const down = used.filter((item) => !item.ok).map((item) => item.name);
  const off = services.length - used.length;
  const base = down.length ? `не отвечают: ${down.join(", ")}` : `все работают (${used.length})`;
  return off ? `${base} · не используются: ${off}` : base;
}

/** ServiceList — список внешних сервисов со статусом, откликом и тем, без чего приложение обойдётся. */
export function ServiceList({ services, checking, onCheck }: { services: ServiceCheck[] | null; checking: boolean; onCheck: () => void }) {
  return (
    <>
      {services && (
        <ul className="service-list">
          {services.map((item) => (
            <li key={item.id} className={`service-row ${health(item)}`}>
              <div className="service-head">
                <i className="dot" />
                <span className="service-name">{item.name}</span>
                <span className="service-state">
                  {item.ok === null ? "выключен" : item.ok ? "работает" : "не отвечает"}
                  {item.ms !== null && ` · ${item.ms} мс`}
                </span>
              </div>
              {item.message && <div className="item-meta">{item.message}</div>}
              {item.ok !== true && <div className="item-meta subtle">Без него: {item.without}</div>}
            </li>
          ))}
        </ul>
      )}
      <button type="button" className="btn-outline wide" disabled={checking} onClick={onCheck}>
        {checking ? "Проверяю…" : services ? "Проверить снова" : "Проверить внешние сервисы"}
      </button>
      <div className="item-meta subtle">
        Приложение работает и без внешних сервисов: журнал, пресеты, аналитика, вес, импорт JSON и резервная база живут на сервере. Внешние
        сервисы добавляют только чат, бота, облачные копии и иконки.
      </div>
    </>
  );
}

/** NetworkSettings — переключатель прокси Vercel для Gemini и Telegram, плюс предупреждение если режим не настроен на сервере. */
export function NetworkSettings({ net, setNet, toast, onChanged }: Props) {
  const [busy, setBusy] = useState(false);

  /** toggleProxy — меняет режим на сервере и просит заново проверить сервисы. */
  async function toggleProxy() {
    if (!net) return;
    setBusy(true);
    try {
      const next = await api.setProxy(!net.use_proxy);
      setNet(next);
      onChanged();
      toast(next.use_proxy ? "Прокси включён: Gemini и Telegram через Vercel" : "Прокси выключен: Gemini и Telegram напрямую");
    } catch (reason) {
      toast(messageOf(reason, "Не удалось переключить режим"));
    } finally {
      setBusy(false);
    }
  }

  const warning = !net
    ? ""
    : net.use_proxy && !net.proxy_configured
      ? "Прокси не настроен на сервере (GEMINI_PROXY_URL и GEMINI_PROXY_TOKEN) — Gemini и бот работать не будут."
      : !net.use_proxy && !net.direct_gemini
        ? "Для работы без прокси на сервере нужен GEMINI_API_KEY — сейчас его нет, Gemini работать не будет."
        : "";

  return (
    <>
      <div className="network-row">
        <span className="network-text">
          <span className="panel-title">Через прокси (Vercel)</span>
          <span className="panel-hint">Включите, если сервер в России: Gemini и Telegram оттуда закрыты. Локально или за рубежом — выключите.</span>
        </span>
        <button
          type="button"
          role="switch"
          aria-checked={net?.use_proxy ?? false}
          aria-label="Режим прокси"
          className={`switch${net?.use_proxy ? " on" : ""}`}
          disabled={!net || busy}
          onClick={() => void toggleProxy()}
        >
          <i />
        </button>
      </div>
      {warning && <div className="field-error">{warning}</div>}
    </>
  );
}
