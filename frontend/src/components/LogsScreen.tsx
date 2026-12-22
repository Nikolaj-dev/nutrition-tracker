import { useEffect, useState } from "react";
import { api, messageOf } from "../api";
import { dayMonth, formatStamp, formatTime, ru, shiftDate, todayKey } from "../format";
import type { ConnectionCheck, LogItem, LogPage, LogSource, LogValue } from "../types";
import { useBackClose } from "../useBackClose";
import { Icon } from "./Icons";

const ZONE = "Asia/Qyzylorda";
const REFRESH_MS = 20_000;
const WRITE_DELAY_MS = 800;
const TABS: { id: LogSource; label: string }[] = [
  { id: "app", label: "Приложение" },
  { id: "gemini", label: "Gemini" },
  { id: "proxy", label: "Прокси" },
];
const LEVEL_LABEL = { info: "OK", warning: "Внимание", error: "Ошибка" } as const;

function dayOf(iso: string): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: ZONE, year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date(iso));
}

function dayTitle(day: string): string {
  const today = todayKey();
  if (day === today) return "Сегодня";
  if (day === shiftDate(today, -1)) return "Вчера";
  return dayMonth(day);
}

function duration(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return "—";
  return ms < 1000 ? `${ms} мс` : `${ru(ms / 1000, 1)} с`;
}

function isLong(value: string): boolean {
  return value.length > 140 || value.includes("\n");
}

function Value({ value }: { value: LogValue }) {
  if (Array.isArray(value)) {
    if (value.length === 0) return <span className="log-muted">—</span>;
    return (
      <ul className="log-list">
        {value.map((item, index) => (
          <li key={index}><Value value={item} /></li>
        ))}
      </ul>
    );
  }
  if (value && typeof value === "object") return <pre className="log-code">{JSON.stringify(value, null, 2)}</pre>;
  const text = value === null || value === "" ? "—" : String(value);
  return isLong(text) ? <pre className="log-code">{text}</pre> : <span>{text}</span>;
}

function LogCard({ item }: { item: LogItem }) {
  const [open, setOpen] = useState(false);
  const details = item.details;
  const expandable = details.length > 0 || item.message.length > 90;
  return (
    <div className={`log-card ${item.level}${open ? " open" : ""}`}>
      <button type="button" className="log-card-head" onClick={() => expandable && setOpen(!open)} aria-expanded={open}>
        <span className="log-dot" />
        <span className="log-main">
          <span className="log-title">{item.title}</span>
          {item.message && <span className="log-message">{item.message}</span>}
        </span>
        <span className="log-side">
          <span className="log-time">{formatTime(item.created_at)}</span>
          {item.duration_ms !== null && <span className="log-ms">{duration(item.duration_ms)}</span>}
        </span>
      </button>
      {open && (
        <div className="log-details">
          <div className="log-row-kv">
            <span>Уровень</span>
            <span className={`log-level ${item.level}`}>{LEVEL_LABEL[item.level]}</span>
          </div>
          <div className="log-row-kv">
            <span>Время</span>
            <span>{formatStamp(item.created_at)}</span>
          </div>
          {details.map(([key, value]) => (
            <div key={key} className={`log-row-kv${typeof value === "string" && isLong(value) ? " stacked" : ""}`}>
              <span>{key}</span>
              <Value value={value} />
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function Summary({ source, page, check, checking, onCheck }: { source: LogSource; page: LogPage; check: ConnectionCheck | null; checking: boolean; onCheck: () => void }) {
  const s = page.summary;
  const stat = (label: string, value: string, tone = "") => (
    <div className={`log-stat ${tone}`}>
      <span className="log-stat-value">{value}</span>
      <span className="log-stat-label">{label}</span>
    </div>
  );

  if (source === "proxy" && s.enabled === false) {
    return <div className="log-summary"><div className="log-summary-note">Прокси не используется: сервер обращается к Gemini напрямую.</div></div>;
  }
  if (source === "gemini" && s.configured === false) {
    return <div className="log-summary error"><div className="log-summary-note">Gemini не настроен на сервере — задайте GEMINI_PROXY_URL и GEMINI_PROXY_TOKEN.</div></div>;
  }

  const health = s.total === 0 ? "off" : source === "proxy" ? (s.last_ok ? "ok" : "error") : s.errors ? "warn" : "ok";
  const headline =
    source === "proxy"
      ? s.total === 0 ? "Запросов ещё не было" : s.last_ok ? "Прокси работает" : "Последний запрос с ошибкой"
      : source === "gemini"
        ? s.total === 0 ? "Запросов за сутки не было" : s.errors ? `Есть ошибки: ${s.errors}` : "Все запросы успешны"
        : s.errors ? `Ошибок за сутки: ${s.errors}` : "Ошибок за сутки нет";

  return (
    <div className={`log-summary ${health}`}>
      <div className="log-summary-head">
        <i className="dot big" />
        <span className="log-summary-title">{headline}</span>
        <span className="log-summary-sub">{s.last_at ? `последнее ${formatTime(s.last_at)}` : "за 24 часа"}</span>
      </div>
      <div className="log-stats">
        {source === "app" && (
          <>
            {stat("событий", ru(s.total))}
            {stat("предупреждений", ru(s.warnings), s.warnings ? "warn" : "")}
            {stat("ошибок", ru(s.errors), s.errors ? "error" : "")}
          </>
        )}
        {source === "gemini" && (
          <>
            {stat("запросов", ru(s.total))}
            {stat("в среднем", duration(s.avg_ms))}
            {stat("токенов", ru(s.tokens ?? 0))}
          </>
        )}
        {source === "proxy" && (
          <>
            {stat("регион", s.region || "—")}
            {stat("в среднем", duration(s.avg_ms))}
            {stat("прокси + сеть", duration(s.avg_overhead_ms))}
          </>
        )}
      </div>
      {source === "gemini" && s.model && <div className="log-summary-note">Модели: {s.model}</div>}
      {source !== "app" && (
        <>
          <button type="button" className="btn-outline wide" disabled={checking} onClick={onCheck}>
            {checking ? "Проверяю…" : "Проверить связь сейчас"}
          </button>
          {check && <div className={`log-check ${check.ok ? "ok" : "error"}`}>{check.ok ? "✓ " : "✕ "}{check.message}</div>}
        </>
      )}
    </div>
  );
}

export function LogsScreen({ onClose }: { onClose: () => void }) {
  const back = useBackClose("logs", onClose);
  const [source, setSource] = useState<LogSource>("app");
  const [errorsOnly, setErrorsOnly] = useState(false);
  const [page, setPage] = useState<LogPage | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [check, setCheck] = useState<ConnectionCheck | null>(null);
  const [checking, setChecking] = useState(false);

  async function load(more = false) {
    setLoading(true);
    try {
      const before = more && page ? page.items[page.items.length - 1]?.id : undefined;
      const next = await api.logs(source, errorsOnly, before);
      setPage((current) => (more && current ? { ...next, items: [...current.items, ...next.items] } : next));
      setError("");
    } catch (reason) {
      setError(messageOf(reason, "Не удалось загрузить журнал"));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    setPage(null);
    setCheck(null);
    void load();
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") void load();
    }, REFRESH_MS);
    return () => window.clearInterval(timer);
  }, [source, errorsOnly]);

  async function runCheck() {
    setChecking(true);
    try {
      setCheck(await api.logsCheck());
    } catch (reason) {
      setCheck({ ok: false, message: messageOf(reason, "Проверка не выполнена") });
    } finally {
      setChecking(false);
      window.setTimeout(() => void load(), WRITE_DELAY_MS);
    }
  }

  async function clear() {
    const label = TABS.find((tab) => tab.id === source)?.label;
    if (!window.confirm(`Очистить журнал «${label}»?`)) return;
    try {
      await api.logsClear(source);
      await load();
    } catch (reason) {
      setError(messageOf(reason, "Не удалось очистить журнал"));
    }
  }

  const groups: { day: string; items: LogItem[] }[] = [];
  for (const item of page?.items ?? []) {
    const day = dayOf(item.created_at);
    if (groups[groups.length - 1]?.day !== day) groups.push({ day, items: [] });
    groups[groups.length - 1].items.push(item);
  }

  return (
    <section className="logs-pane">
      <div className="logs-header">
        <button type="button" className="icon-btn tg-back" aria-label="Назад" onClick={back.close}>
          <Icon name="chevron" size={22} />
        </button>
        <span className="logs-title">Журнал событий</span>
        <button type="button" className={`icon-btn${loading ? " spinning" : ""}`} aria-label="Обновить" onClick={() => void load()}>
          <Icon name="refresh" size={18} />
        </button>
        <button type="button" className="icon-btn" aria-label="Очистить журнал" onClick={() => void clear()}>
          <Icon name="trash" size={17} />
        </button>
      </div>

      <div className="logs-tabs" role="tablist">
        {TABS.map((tab) => (
          <button key={tab.id} type="button" role="tab" aria-selected={source === tab.id} className={source === tab.id ? "active" : ""} onClick={() => setSource(tab.id)}>
            {tab.label}
            {!!page?.badges[tab.id] && <span className="logs-badge">{page.badges[tab.id]}</span>}
          </button>
        ))}
      </div>

      <div className="logs-body">
        {page && <Summary source={source} page={page} check={check} checking={checking} onCheck={() => void runCheck()} />}

        <div className="logs-filter">
          <button type="button" className={!errorsOnly ? "active" : ""} onClick={() => setErrorsOnly(false)}>Все события</button>
          <button type="button" className={errorsOnly ? "active" : ""} onClick={() => setErrorsOnly(true)}>Только проблемы</button>
        </div>

        {error && <div className="detail-box error">{error}</div>}
        {!page && !error && <div className="muted-center">Загрузка…</div>}
        {page && page.items.length === 0 && <div className="muted-center">{errorsOnly ? "Проблем за сутки не найдено 🎉" : "За последние 24 часа событий нет"}</div>}

        {groups.map((group) => (
          <div key={group.day} className="log-group">
            <div className="log-day">{dayTitle(group.day)}</div>
            {group.items.map((item) => <LogCard key={item.id} item={item} />)}
          </div>
        ))}

        {page?.has_more && (
          <button type="button" className="btn-outline wide" disabled={loading} onClick={() => void load(true)}>
            {loading ? "Загружаю…" : "Показать ещё"}
          </button>
        )}
        <div className="item-meta center">Показаны события за последние 24 часа. Список обновляется сам каждые 20 секунд.</div>
      </div>
    </section>
  );
}
