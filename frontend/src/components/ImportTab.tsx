import { useEffect, useRef, useState, type DragEvent } from "react";
import type { Shared } from "../App";
import { api, isDevMode, messageOf, setDevMode } from "../api";
import { formatStamp, ru, syncTypeLabel } from "../format";
import type { Settings, SyncStatus } from "../types";

const SAMPLE = `{
  "id": "2026-12-17_09-15-00_1",
  "recorded_at": "2026-12-17T09:15:00+05:00",
  "consumed_date": "2026-12-17",
  "entry_type": "drink",
  "item_name": "Молоко 6%",
  "amount_text": "~50 мл",
  "grams_est": 50,
  "calories": 42,
  "calories_dev": 5,
  "protein": 1.4,
  "fat": 3.0,
  "carbs": 2.4,
  "fiber": 0
}`;

const GOAL_FIELDS: { key: keyof Omit<Settings, "updated_at" | "current_weight_kg">; label: string }[] = [
  { key: "calorie_corridor_min", label: "Норма от, HP" },
  { key: "daily_calorie_target", label: "Норма до (лимит), HP" },
  { key: "maintenance_calories", label: "Поддержание, ккал" },
  { key: "daily_water_target_ml", label: "Вода, мл" },
  { key: "protein_target_g", label: "Белок, г" },
  { key: "fat_target_g", label: "Жир, г" },
  { key: "carbs_target_g", label: "Углеводы, г" },
  { key: "fiber_target_g", label: "Клетчатка, г" },
];

type Report = { ok: boolean; text: string };

export function ImportTab({ date, setDate, toast, logout }: Shared) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState("");
  const [report, setReport] = useState<Report | null>(null);
  const [dragOver, setDragOver] = useState(false);
  const [showFormat, setShowFormat] = useState(false);
  const [goals, setGoals] = useState<Record<string, string> | null>(null);
  const [status, setStatus] = useState<SyncStatus | null>(null);
  const [confirmRestore, setConfirmRestore] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const devMode = isDevMode();

  async function loadSystem() {
    try {
      const [settings, syncStatus] = await Promise.all([api.settings(), api.syncStatus()]);
      setGoals(Object.fromEntries(GOAL_FIELDS.map(({ key }) => [key, String(settings[key])])));
      setStatus(syncStatus);
    } catch (reason) {
      setReport({ ok: false, text: messageOf(reason, "Не удалось загрузить настройки") });
    }
  }

  useEffect(() => {
    void loadSystem();
  }, []);

  async function importDocuments(documents: { name: string; body: string }[]) {
    setBusy("import");
    setReport(null);
    const lines: string[] = [];
    let ok = true;
    let total = 0;
    const touched = new Set<string>();
    for (const doc of documents) {
      try {
        const result = await api.importJson(doc.body);
        total += result.items_processed;
        result.dates.forEach((day) => touched.add(day));
        lines.push(`${doc.name}: ${result.details}`);
        if (result.backup_status !== "success") {
          ok = false;
          lines.push(`Резервная база: ${result.backup_details}`);
        }
      } catch (reason) {
        ok = false;
        lines.push(`${doc.name}: ${messageOf(reason, "не удалось записать")}`);
      }
    }
    setReport({ ok, text: lines.join("\n") });
    if (total > 0) {
      toast(`Записано в базу: ${total}`);
      const days = [...touched].sort();
      if (days.length && !touched.has(date)) setDate(days[days.length - 1]);
      setText("");
    }
    setBusy("");
    await loadSystem();
  }

  async function importFiles(files: FileList | null) {
    if (!files || files.length === 0) return;
    const documents = await Promise.all([...files].map(async (file) => ({ name: file.name, body: await file.text() })));
    await importDocuments(documents);
    if (fileInput.current) fileInput.current.value = "";
  }

  function onDrop(event: DragEvent<HTMLLabelElement>) {
    event.preventDefault();
    setDragOver(false);
    void importFiles(event.dataTransfer.files);
  }

  async function saveGoals() {
    if (!goals) return;
    setBusy("goals");
    try {
      const body: Record<string, number> = {};
      for (const { key, label } of GOAL_FIELDS) {
        const value = Number(goals[key].replace(",", "."));
        if (!Number.isInteger(value) || value < 0) throw new Error(`${label}: нужно целое число`);
        body[key] = value;
      }
      await api.patchSettings(body);
      toast("Цели сохранены");
      await loadSystem();
    } catch (reason) {
      setReport({ ok: false, text: messageOf(reason, "Не удалось сохранить цели") });
    } finally {
      setBusy("");
    }
  }

  async function runBackup() {
    setBusy("backup");
    try {
      const result = await api.backupNow();
      setReport({ ok: result.status === "success", text: result.details });
      await loadSystem();
    } catch (reason) {
      setReport({ ok: false, text: messageOf(reason, "Бэкап не выполнен") });
    } finally {
      setBusy("");
    }
  }

  function toggleDevMode() {
    setDevMode(!devMode);
    window.location.reload();
  }

  async function resetDevData() {
    setBusy("dev");
    try {
      const result = await api.devReset();
      toast(result.details);
      await loadSystem();
    } catch (reason) {
      setReport({ ok: false, text: messageOf(reason, "Не удалось пересоздать тестовые данные") });
    } finally {
      setBusy("");
    }
  }

  async function runRestore() {
    setConfirmRestore(false);
    setBusy("restore");
    try {
      const result = await api.restoreAll();
      setReport({ ok: result.status === "success", text: result.details });
      if (result.status === "success") toast("История восстановлена");
      await loadSystem();
    } catch (reason) {
      setReport({ ok: false, text: messageOf(reason, "Восстановление не выполнено") });
    } finally {
      setBusy("");
    }
  }

  return (
    <section>
      <div className="section-head">
        <h2 className="section-title">Импорт провизии (JSON)</h2>
        <button type="button" className="fold-btn" onClick={() => setShowFormat(!showFormat)}>
          {showFormat ? "Скрыть формат" : "Формат файла"}
        </button>
      </div>

      {showFormat && (
        <div className="detail-box">
          Один объект, массив объектов или <b>{'{"entries": [...]}'}</b>. Обязательны <b>recorded_at</b>, <b>entry_type</b> (food / drink),{" "}
          <b>item_name</b> и <b>calories</b>. Если <b>id</b> не указан, он будет создан из времени. Повторный импорт того же файла обновляет записи, а не
          дублирует их. Для напитков <b>grams_est</b> — это миллилитры, они идут в гидратацию.
          <div className="code-box">{SAMPLE}</div>
        </div>
      )}

      <label
        className={`drop-zone${dragOver ? " over" : ""}`}
        onDragOver={(event) => {
          event.preventDefault();
          setDragOver(true);
        }}
        onDragLeave={() => setDragOver(false)}
        onDrop={onDrop}
      >
        <span className="drop-ico">📎</span>
        <span className="drop-title">{busy === "import" ? "Записываю…" : "Выбрать JSON-файл"}</span>
        <span className="drop-sub">или перетащить сюда • можно несколько файлов</span>
        <input
          ref={fileInput}
          type="file"
          accept=".json,application/json"
          multiple
          style={{ display: "none" }}
          disabled={busy !== ""}
          onChange={(event) => void importFiles(event.target.files)}
        />
      </label>

      <textarea
        className="form-input json-area"
        value={text}
        onChange={(event) => setText(event.target.value)}
        placeholder="…или вставьте JSON сюда"
      />
      <button
        type="button"
        className="btn-sm wide"
        disabled={busy !== "" || !text.trim()}
        onClick={() => void importDocuments([{ name: "Вставка", body: text }])}
      >
        {busy === "import" ? "Записываю…" : "Записать в базу"}
      </button>

      {report && (
        <div className={`detail-box ${report.ok ? "ok" : "error"}`} style={{ marginTop: 10, whiteSpace: "pre-line" }}>
          {report.text}
        </div>
      )}

      <div className="section-head spaced">
        <h2 className="section-title">Цели и нормы</h2>
      </div>
      <div className="goal-grid">
        {GOAL_FIELDS.map(({ key, label }) => (
          <label key={key} className="goal-field">
            <span className="goal-label">{label}</span>
            <input
              className="form-input"
              inputMode="numeric"
              value={goals?.[key] ?? ""}
              onChange={(event) => setGoals((current) => current && { ...current, [key]: event.target.value })}
            />
          </label>
        ))}
      </div>
      <button type="button" className="btn-sm wide" disabled={!goals || busy !== ""} onClick={() => void saveGoals()}>
        Сохранить цели
      </button>

      <div className="section-head spaced">
        <h2 className="section-title">Резервная база</h2>
      </div>
      <div className="cal-box">
        <div className="sys-row"><span>Записей в базе</span><span>{status ? ru(status.entries_count) : "—"}</span></div>
        <div className="sys-row"><span>Дней в зеркале</span><span>{status?.mirrored_days ?? "—"}</span></div>
        <div className="sys-row">
          <span>Последний бэкап</span>
          <span className={status?.last_backup_status === "error" ? "log-err" : ""}>
            {status?.backup_available === false ? "база недоступна" : status?.last_backup_at ? formatStamp(status.last_backup_at) : "ещё не было"}
          </span>
        </div>
        <div className="sys-row">
          <span>Последний импорт</span>
          <span>{status?.last_import_at ? formatStamp(status.last_import_at) : "ещё не было"}</span>
        </div>
        <div className="btn-col">
          <button type="button" className="btn-sm wide" disabled={busy !== "" || devMode} onClick={() => void runBackup()}>
            {busy === "backup" ? "Выгружаю…" : "Выгрузить бэкап сейчас"}
          </button>
          <button type="button" className="btn-sm wide danger" disabled={busy !== "" || devMode} onClick={() => setConfirmRestore(true)}>
            {busy === "restore" ? "Восстанавливаю…" : "Восстановить всю историю из резерва"}
          </button>
        </div>
        <div className="card-list">
          {(status?.recent_logs ?? []).map((log) => (
            <div key={log.id} className="log-row">
              <div className="log-head">
                <span>{syncTypeLabel(log.sync_type)}</span>
                <span className={log.status === "success" ? "log-ok" : "log-err"}>{log.status === "success" ? "успех" : "ошибка"}</span>
              </div>
              <div className="item-meta">{formatStamp(log.created_at)} • {log.items_processed}</div>
              {log.details && <div className="item-meta">{log.details}</div>}
            </div>
          ))}
          {status && status.recent_logs.length === 0 && <div className="item-meta">Операций пока не было.</div>}
        </div>
      </div>

      <div className="section-head spaced">
        <h2 className="section-title">Режим разработчика</h2>
      </div>
      <div className="cal-box">
        <div className="dev-row">
          <span className="item-meta" style={{ marginTop: 0 }}>
            {devMode
              ? "Включён: показываются тестовые данные за месяц. Настоящие записи и резервная база не затрагиваются."
              : "Покажет тестовые данные за месяц вместо настоящих. Настоящие записи останутся нетронутыми."}
          </span>
          <button type="button" className={`seg-btn${devMode ? " active" : ""}`} style={{ flex: "none" }} onClick={toggleDevMode}>
            {devMode ? "Выключить" : "Включить"}
          </button>
        </div>
        {devMode && (
          <div className="btn-col">
            <button type="button" className="btn-sm wide" disabled={busy !== ""} onClick={() => void resetDevData()}>
              {busy === "dev" ? "Пересоздаю…" : "Пересоздать тестовые данные"}
            </button>
          </div>
        )}
      </div>

      {logout && (
        <button type="button" className="btn-sm wide" style={{ marginTop: 16 }} onClick={logout}>
          Выйти из аккаунта
        </button>
      )}

      {confirmRestore && (
        <div className="modal-backdrop">
          <div className="modal-card">
            <h3 className="section-title">Заменить локальную базу?</h3>
            <p className="modal-text">
              Текущие записи, вода и вес будут удалены и собраны заново из зеркал резервной базы. Пресеты и цели тоже возьмутся из резерва.
            </p>
            <div className="modal-actions">
              <button type="button" className="btn-sm wide" onClick={() => setConfirmRestore(false)}>Отмена</button>
              <button type="button" className="btn-sm wide danger" onClick={() => void runRestore()}>Восстановить</button>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
