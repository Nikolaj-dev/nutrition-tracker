import { useEffect, useRef, useState, type DragEvent, type ReactNode } from "react";
import type { Shared } from "../App";
import { api, isDevMode, messageOf, setDevMode } from "../api";
import { formatStamp, ru, syncTypeLabel } from "../format";
import { GEM_INSTRUCTION } from "../gemInstruction";
import type { NetworkState, ServiceCheck, Settings, SettingsSection, SyncAction, SyncStatus } from "../types";
import { Icon } from "./Icons";
import { LogsScreen } from "./LogsScreen";
import { NetworkSettings, ServiceList, networkHint, servicesHint } from "./NetworkSettings";
import { type ServerCheck, ServerStatus, checkServer, serverHint } from "./ServerStatus";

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
  "fiber": 0,
  "water_ml": 44
}`;

type GoalKey = keyof Omit<Settings, "updated_at" | "current_weight_kg" | "basis">;
type GoalField = { key: GoalKey; label: string; unit: string; color?: string };

const GOAL_GROUPS: { title: string; fields: GoalField[] }[] = [
  {
    title: "Калории",
    fields: [
      { key: "calorie_corridor_min", label: "Норма от", unit: "HP" },
      { key: "daily_calorie_target", label: "Лимит", unit: "HP" },
      { key: "maintenance_calories", label: "Поддержание", unit: "ккал" },
      { key: "daily_water_target_ml", label: "Вода", unit: "мл", color: "var(--water)" },
    ],
  },
  {
    title: "БЖУ и клетчатка",
    fields: [
      { key: "protein_target_g", label: "Белки", unit: "г", color: "var(--protein)" },
      { key: "fat_target_g", label: "Жиры", unit: "г", color: "var(--fat)" },
      { key: "carbs_target_g", label: "Углеводы", unit: "г", color: "var(--carb)" },
      { key: "fiber_target_g", label: "Клетчатка", unit: "г", color: "var(--fiber)" },
    ],
  },
];
type Report = { section: SettingsSection; ok: boolean; text: string };
type Restore = "backup" | "drive" | "github" | "file";
type Health = "ok" | "warn" | "error" | "off";

const RESTORE_TEXT: Record<Restore, { title: string; text: string }> = {
  backup: {
    title: "Восстановить из резервной базы?",
    text: "Текущие записи, вода и вес будут удалены и собраны заново из зеркал резервной базы на сервере. Пресеты и цели тоже возьмутся из неё.",
  },
  drive: {
    title: "Восстановить с Google Drive?",
    text: "Текущие записи, вода и вес будут удалены и собраны заново из файлов в папке бэкапов на Google Drive. Пресеты и цели тоже возьмутся оттуда, а резервная база обновится под восстановленные данные.",
  },
  github: {
    title: "Восстановить с GitHub?",
    text: "Текущие записи, вода и вес будут удалены и собраны заново из закрытого репозитория бэкапов на GitHub. Пресеты, цели, каталог и фото тоже возьмутся оттуда, а резервная база обновится под восстановленные данные.",
  },
  file: {
    title: "Восстановить из файла?",
    text: "Текущие записи, вода и вес будут заменены данными из файла полной копии. Пресеты, цели, каталог продуктов и фото тоже возьмутся из него. После этого резервная база и Google Drive обновятся под восстановленные данные.",
  },
};

/** backupHealth — цвет и подпись плитки резервной базы по syncStatus. */
function backupHealth(status: SyncStatus | null): { health: Health; text: string } {
  if (!status) return { health: "off", text: "—" };
  if (status.backup_available === false) return { health: "error", text: "недоступна" };
  if (status.last_backup_status === "error") return { health: "error", text: "ошибка" };
  return status.last_backup_at ? { health: "ok", text: formatStamp(status.last_backup_at) } : { health: "warn", text: "ещё не было" };
}

/** driveHealth — цвет и подпись Google Drive: выключен, ошибка, очередь дней или время последней выгрузки. */
function driveHealth(status: SyncStatus | null): { health: Health; text: string } {
  if (!status) return { health: "off", text: "—" };
  const drive = status.drive;
  if (!drive.enabled) return { health: "off", text: "не настроен" };
  if (drive.last_error) return { health: "error", text: "ошибка" };
  if (drive.pending_days) return { health: "warn", text: `в очереди ${drive.pending_days} дн.` };
  return drive.last_success_at ? { health: "ok", text: formatStamp(drive.last_success_at) } : { health: "warn", text: "ждёт выгрузки" };
}

/** githubHealth — цвет и подпись GitHub-бэкапа, по той же схеме что у Drive. */
function githubHealth(status: SyncStatus | null): { health: Health; text: string } {
  if (!status) return { health: "off", text: "—" };
  const github = status.github;
  if (!github?.enabled) return { health: "off", text: "не настроен" };
  if (github.last_error) return { health: "error", text: "ошибка" };
  if (github.pending_days) return { health: "warn", text: `в очереди ${github.pending_days} дн.` };
  return github.last_success_at ? { health: "ok", text: formatStamp(github.last_success_at) } : { health: "warn", text: "ждёт выгрузки" };
}

type Props = Shared & { active: boolean; focus: SettingsSection | null };

/** SettingsTab — вкладка настроек: сервер, цели, бэкапы, импорт, прокси, Telegram, журнал событий и DEV-режим. */
export function SettingsTab({ date, setDate, toast, logout, focus, goTo, active }: Props) {
  const [open, setOpen] = useState<Set<SettingsSection>>(() => new Set<SettingsSection>(focus ? [focus, "server", "services"] : ["server", "services"]));
  const [server, setServer] = useState<ServerCheck | null>(null);
  const [pinging, setPinging] = useState(false);
  const [jsonPaste, setJsonPaste] = useState("");
  const [busy, setBusy] = useState("");
  const [report, setReport] = useState<Report | null>(null);
  const [dragOver, setDragOver] = useState(false);
  const [showFormat, setShowFormat] = useState(false);
  const [showLog, setShowLog] = useState(false);
  const [norms, setNorms] = useState<Settings | null>(null);
  const [status, setStatus] = useState<SyncStatus | null>(null);
  const [confirmRestore, setConfirmRestore] = useState<Restore | null>(null);
  const [showLogs, setShowLogs] = useState(false);
  const [logErrors, setLogErrors] = useState(0);
  const [net, setNet] = useState<NetworkState | null>(null);
  const [services, setServices] = useState<ServiceCheck[] | null>(null);
  const [checking, setChecking] = useState(false);
  const [restoreText, setRestoreText] = useState("");
  const fileInput = useRef<HTMLInputElement>(null);
  const restoreInput = useRef<HTMLInputElement>(null);
  const devMode = isDevMode();

  /** loadSystem — цели, статус бэкапов и число ошибок в журнале событий. */
  async function loadSystem() {
    try {
      const [settings, syncStatus] = await Promise.all([api.settings(), api.syncStatus()]);
      setNorms(settings);
      setStatus(syncStatus);
      api.logs("app", true).then(
        (page) => setLogErrors(Object.values(page.badges).reduce((sum, count) => sum + count, 0)),
        () => undefined,
      );
    } catch (reason) {
      setReport({ section: "goals", ok: false, text: messageOf(reason, "Не удалось загрузить настройки") });
    }
  }

  /** checkServices — проверка внешних сервисов и обновление режима сети. */
  async function checkServices() {
    setChecking(true);
    try {
      const result = await api.checkServices();
      setNet(result.network);
      setServices(result.services);
    } catch (reason) {
      toast(messageOf(reason, "Проверка сервисов не удалась"));
    } finally {
      setChecking(false);
    }
  }

  /** pingServer — ручная проверка сервера с тостом об отклике. */
  async function pingServer() {
    setPinging(true);
    const result = await checkServer();
    setServer(result);
    setPinging(false);
    if (result.ok) toast(`Сервер на связи: ${result.ms} мс`);
  }

  useEffect(() => {
    if (!active) return;
    void loadSystem();
    api.network().then(setNet, () => undefined);
    setPinging(true);
    checkServer().then((result) => {
      setServer(result);
      setPinging(false);
    });
  }, [active]);

  useEffect(() => {
    if (!focus) return;
    setOpen((current) => new Set(current).add(focus));
    requestAnimationFrame(() => document.getElementById(`settings-${focus}`)?.scrollIntoView({ behavior: "smooth", block: "start" }));
  }, [focus]);

  /** toggle — открывает или закрывает панель настроек. */
  function toggle(section: SettingsSection) {
    setOpen((current) => {
      const nextOpen = new Set(current);
      if (nextOpen.has(section)) nextOpen.delete(section);
      else nextOpen.add(section);
      return nextOpen;
    });
  }

  /** openSection — раскрывает панель и прокручивает к ней (плитки бэкапа сверху). */
  function openSection(section: SettingsSection) {
    setOpen((current) => new Set(current).add(section));
    requestAnimationFrame(() => document.getElementById(`settings-${section}`)?.scrollIntoView({ behavior: "smooth", block: "start" }));
  }

  /** importDocuments — по очереди импортирует JSON-документы, собирает отчёт и прыгает на последний затронутый день. */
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
    setReport({ section: "import", ok, text: lines.join("\n") });
    if (total > 0) {
      toast(`Записано в базу: ${total}`);
      const days = [...touched].sort();
      if (days.length && !touched.has(date)) setDate(days[days.length - 1]);
      setJsonPaste("");
    }
    setBusy("");
    await loadSystem();
  }

  /** importFiles — читает выбранные JSON-файлы и передаёт их в importDocuments. */
  async function importFiles(files: FileList | null) {
    if (!files || files.length === 0) return;
    const documents = await Promise.all([...files].map(async (file) => ({ name: file.name, body: await file.text() })));
    await importDocuments(documents);
    if (fileInput.current) fileInput.current.value = "";
  }

  /** onDrop — импорт файлов, брошенных на зону выбора JSON. */
  function onDrop(event: DragEvent<HTMLLabelElement>) {
    event.preventDefault();
    setDragOver(false);
    void importFiles(event.dataTransfer.files);
  }

  /** runAction — общая обёртка бэкапа/восстановления: busy, отчёт в панели копий и тост при успехе. */
  async function runAction(kind: string, action: () => Promise<SyncAction>, success: string, failure: string) {
    setBusy(kind);
    setReport(null);
    try {
      const result = await action();
      setReport({ section: "backup", ok: result.status === "success", text: result.details });
      if (result.status === "success") toast(success);
      await loadSystem();
    } catch (reason) {
      setReport({ section: "backup", ok: false, text: messageOf(reason, failure) });
    } finally {
      setBusy("");
    }
  }

  /** checkInbox — ручная проверка папки Gemini на Google Drive. */
  async function checkInbox() {
    setBusy("inbox");
    setReport(null);
    try {
      const result = await api.syncInbox();
      setReport({ section: "inbox", ok: result.status === "success", text: result.details });
      if (result.items_processed) toast(`Из Drive записано: ${result.items_processed}`);
      await loadSystem();
    } catch (reason) {
      setReport({ section: "inbox", ok: false, text: messageOf(reason, "Не удалось проверить Drive") });
    } finally {
      setBusy("");
    }
  }

  /** copyInstruction — копирует инструкцию для Gem в буфер обмена. */
  async function copyInstruction() {
    try {
      await navigator.clipboard.writeText(GEM_INSTRUCTION);
      toast("Инструкция скопирована");
    } catch {
      toast("Не удалось скопировать — выделите текст вручную");
    }
  }

  /** downloadFull — скачивает полную копию базы как JSON-файл. */
  async function downloadFull() {
    setBusy("export");
    try {
      const fullExport = await api.exportFull();
      const blob = new Blob([JSON.stringify(fullExport, null, 1)], { type: "application/json" });
      const link = document.createElement("a");
      link.href = URL.createObjectURL(blob);
      link.download = `anemobook-${new Date().toISOString().slice(0, 10)}.json`;
      link.click();
      URL.revokeObjectURL(link.href);
      toast("Полная копия скачана");
    } catch (reason) {
      setReport({ section: "backup", ok: false, text: messageOf(reason, "Не удалось скачать копию") });
    } finally {
      setBusy("");
    }
  }

  /** pickRestoreFile — читает файл полной копии и открывает подтверждение восстановления. */
  async function pickRestoreFile(files: FileList | null) {
    const file = files?.[0];
    if (restoreInput.current) restoreInput.current.value = "";
    if (!file) return;
    setRestoreText(await file.text());
    setConfirmRestore("file");
  }

  /** runRestore — запускает выбранное восстановление после подтверждения в модалке. */
  function runRestore(source: Restore) {
    setConfirmRestore(null);
    if (source === "file") {
      const restoreBody = restoreText;
      setRestoreText("");
      void runAction("restore-file", () => api.restoreFile(restoreBody), "История восстановлена из файла", "Восстановление не выполнено");
      return;
    }
    if (source === "drive") void runAction("restore-drive", api.restoreDrive, "История восстановлена с Google Drive", "Восстановление не выполнено");
    else if (source === "github") void runAction("restore-github", api.restoreGithub, "История восстановлена с GitHub", "Восстановление не выполнено");
    else void runAction("restore", api.restoreAll, "История восстановлена", "Восстановление не выполнено");
  }

  /** toggleDevMode — переключает DEV и перезагружает страницу, чтобы все вкладки взяли новый режим. */
  function toggleDevMode() {
    setDevMode(!devMode);
    window.location.reload();
  }

  /** resetDevData — пересоздаёт тестовые данные DEV-режима. */
  async function resetDevData() {
    setBusy("dev");
    try {
      const result = await api.devReset();
      toast(result.details);
      await loadSystem();
    } catch (reason) {
      setReport({ section: "dev", ok: false, text: messageOf(reason, "Не удалось пересоздать тестовые данные") });
    } finally {
      setBusy("");
    }
  }

  /** sendTelegramReport — просит бота прислать отчёт за вчера и пишет результат в панель. */
  async function sendTelegramReport() {
    setBusy("telegram");
    setReport(null);
    try {
      const result = await api.telegramReport();
      setReport({ section: "telegram", ok: true, text: `Отчёт за вчера отправлен в Telegram (получателей: ${result.sent}).` });
    } catch (reason) {
      setReport({ section: "telegram", ok: false, text: messageOf(reason, "Не удалось отправить отчёт") });
    } finally {
      setBusy("");
    }
  }

  const backup = backupHealth(status);
  const drive = driveHealth(status);
  const github = githubHealth(status);
  /** reportFor — блок отчёта операции, если он относится к этой секции. */
  const reportFor = (section: SettingsSection) =>
    report?.section === section && <div className={`detail-box ${report.ok ? "ok" : "error"} pre-line`}>{report.text}</div>;
  const goalSummary = norms
    ? `${ru(norms.calorie_corridor_min)}–${ru(norms.daily_calorie_target)} HP · вода ${ru(norms.daily_water_target_ml)} мл · по весу ${ru(norms.current_weight_kg)} кг`
    : "считаются по весу";
  const basis = norms?.basis;
  const backupSummary = devMode ? "в DEV-режиме не используются" : `база: ${backup.text} · GitHub: ${github.text}`;
  const logs = status?.recent_logs ?? [];
  const inboxSummary = devMode
    ? "в DEV-режиме не используется"
    : !status?.drive.enabled
      ? "Drive не настроен"
      : status.drive.inbox.checked_at
        ? `проверено ${formatStamp(status.drive.inbox.checked_at)}`
        : "проверка раз в час";

  return (
    <section className="settings">
      <div className="section-head"><h2 className="section-title">Настройки</h2></div>

      <div className="stat-tiles">
        <div className="stat-tile">
          <span className="stat-label">Записей</span>
          <span className="stat-value">{status ? ru(status.entries_count) : "—"}</span>
        </div>
        <button type="button" className={`stat-tile ${devMode ? "off" : backup.health}`} onClick={() => openSection("backup")}>
          <span className="stat-label"><i className="dot" />Резервная база</span>
          <span className="stat-value small">{devMode ? "DEV" : backup.text}</span>
        </button>
        <button type="button" className={`stat-tile ${devMode ? "off" : github.health}`} onClick={() => openSection("backup")}>
          <span className="stat-label"><i className="dot" />GitHub</span>
          <span className="stat-value small">{devMode ? "DEV" : github.text}</span>
        </button>
      </div>

      <div className="group-title">Состояние</div>
      <Panel id="server" icon="🖥️" title="Сервер" hint={serverHint(server, pinging)} open={open.has("server")} onToggle={() => toggle("server")}>
        <ServerStatus check={server} checking={pinging} onCheck={() => void pingServer()} />
      </Panel>
      <Panel id="services" icon="📡" title="Внешние сервисы" hint={servicesHint(services, checking)} open={open.has("services")} onToggle={() => toggle("services")}>
        <ServiceList services={services} checking={checking} onCheck={() => void checkServices()} />
      </Panel>

      <div className="group-title">Питание</div>
      <button type="button" className="panel panel-link" onClick={() => goTo("chat")}>
        <span className="panel-head">
          <span className="panel-ico">💬</span>
          <span className="panel-text">
            <span className="panel-title">Чат с Gemini</span>
            <span className="panel-hint">записать еду текстом или по фото — то же умеет Telegram-бот</span>
          </span>
          <span className="acc-chevron side"><Icon name="chevron" size={16} /></span>
        </span>
      </button>
      <Panel id="goals" icon="🎯" title="Цели и нормы" hint={goalSummary} open={open.has("goals")} onToggle={() => toggle("goals")}>
        {reportFor("goals")}
        {GOAL_GROUPS.map((group) => (
          <div key={group.title} className="goal-group">
            <div className="sub-title">{group.title}</div>
            <div className="goal-grid">
              {group.fields.map(({ key, label, unit, color }) => (
                <div key={key} className="goal-field">
                  <span className="goal-label">
                    {color && <i className="dot" style={{ background: color }} />}
                    {label}
                  </span>
                  <span className="goal-value">
                    {norms ? ru(norms[key]) : "—"} <span className="unit">{unit}</span>
                  </span>
                </div>
              ))}
            </div>
          </div>
        ))}
        {basis && (
          <div className="item-meta subtle">
            Считается автоматически при каждом обновлении веса (вкладка «Вес»). Формула Миффлина–Сан Жеора: мужчина, {basis.age} лет, рост{" "}
            {basis.height_cm} см, вес {ru(basis.weight_kg)} кг → обмен {ru(basis.bmr)} ккал × активность {basis.activity} = поддержание. Лимит на 17 %
            ниже поддержания, нижняя граница — на 28 %. Белки {basis.protein_g_per_kg} г на кг, жиры {Math.round(basis.fat_share * 100)} % калорий,
            углеводы — остальное, клетчатка 14 г на 1000 ккал, вода {basis.water_ml_per_kg} мл на кг.
          </div>
        )}
      </Panel>

      <div className="group-title">Данные</div>
      <Panel id="backup" icon="🛡️" title="Резервные копии" hint={backupSummary} open={open.has("backup")} onToggle={() => toggle("backup")}>
        {reportFor("backup")}
        {devMode && <div className="detail-box">В DEV-режиме резервная база и Google Drive не используются — выключите DEV, чтобы управлять бэкапами.</div>}

        <div className={`source-card ${backup.health}`}>
          <div className="source-head">
            <span className="source-ico">🗄️</span>
            <span className="source-title">
              Резервная база
              <span className="source-sub">отдельная база на сервере, зеркало каждого дня</span>
            </span>
            <i className="dot big" />
          </div>
          <div className="sys-row"><span>Последний бэкап</span><span>{backup.text}</span></div>
          <div className="sys-row"><span>Дней в зеркале</span><span>{status?.mirrored_days ?? "—"}</span></div>
        </div>

        <div className={`source-card ${drive.health}`}>
          <div className="source-head">
            <span className="source-ico">☁️</span>
            <span className="source-title">
              Google Drive
              <span className="source-sub">папка «Nutrition_Backups»: месяц / неделя / день</span>
            </span>
            <i className="dot big" />
          </div>
          <div className="sys-row"><span>Последняя выгрузка</span><span>{status?.drive.last_success_at ? formatStamp(status.drive.last_success_at) : drive.text}</span></div>
          {!!status?.drive.pending_days && <div className="sys-row"><span>В очереди</span><span>{status.drive.pending_days} дн.</span></div>}
          {status?.drive.last_error && <div className="field-error">{status.drive.last_error}</div>}
        </div>

        <div className={`source-card ${github.health}`}>
          <div className="source-head">
            <span className="source-ico">🐙</span>
            <span className="source-title">
              GitHub
              <span className="source-sub">{status?.github.repo || "закрытый репозиторий"}: дни, цели, пресеты, фото</span>
            </span>
            <i className="dot big" />
          </div>
          <div className="sys-row"><span>Последняя выгрузка</span><span>{status?.github.last_success_at ? formatStamp(status.github.last_success_at) : github.text}</span></div>
          {!!status?.github.pending_days && <div className="sys-row"><span>В очереди</span><span>{status.github.pending_days} дн.</span></div>}
          {status?.github.last_error && <div className="field-error">{status.github.last_error}</div>}
        </div>

        <button
          type="button"
          className="btn-primary wide"
          disabled={busy !== "" || devMode}
          onClick={() => void runAction("backup", api.backupNow, "Бэкап выполнен", "Бэкап не выполнен")}
        >
          {busy === "backup" ? "Выгружаю…" : "Сделать бэкап сейчас"}
        </button>
        <div className="item-meta center">Обновит резервную базу и выгрузит все дни на GitHub и Google Drive. Плановый бэкап — каждые 8 часов.</div>

        <div className="sub-title">Восстановление</div>
        <div className="restore-grid">
          <button type="button" className="btn-sm danger" disabled={busy !== "" || devMode} onClick={() => setConfirmRestore("backup")}>
            {busy === "restore" ? "Восстанавливаю…" : "Из резервной базы"}
          </button>
          <button type="button" className="btn-sm danger" disabled={busy !== "" || devMode || !status?.drive.enabled} onClick={() => setConfirmRestore("drive")}>
            {busy === "restore-drive" ? "Читаю Drive…" : "С Google Drive"}
          </button>
          <button type="button" className="btn-sm danger" disabled={busy !== "" || devMode || !status?.github.enabled} onClick={() => setConfirmRestore("github")}>
            {busy === "restore-github" ? "Читаю GitHub…" : "С GitHub"}
          </button>
          <button type="button" className="btn-sm danger" disabled={busy !== "" || devMode} onClick={() => restoreInput.current?.click()}>
            {busy === "restore-file" ? "Восстанавливаю…" : "Из файла"}
          </button>
          <input
            ref={restoreInput}
            type="file"
            accept=".json,.txt,application/json,text/plain"
            style={{ display: "none" }}
            onChange={(event) => void pickRestoreFile(event.target.files)}
          />
        </div>

        <div className="sub-title">Полная копия одним файлом</div>
        <button type="button" className="btn-outline wide" disabled={busy !== ""} onClick={() => void downloadFull()}>
          {busy === "export" ? "Собираю…" : "Скачать всю базу (JSON)"}
        </button>
        <div className="item-meta center">
          Все дни (записи, вода, вес), цели, пресеты, каталог продуктов и свои фото. Этот файл можно вернуть кнопкой «Из файла».
        </div>

        <button type="button" className="fold-row" onClick={() => setShowLog(!showLog)} aria-expanded={showLog}>
          <span>История операций{logs.length ? ` (${logs.length})` : ""}</span>
          <span className={`acc-chevron${showLog ? " up" : ""}`}><Icon name="chevron" size={14} /></span>
        </button>
        {showLog && (
          <div className="card-list">
            {logs.map((log) => (
              <div key={log.id} className="log-row">
                <div className="log-head">
                  <span>{syncTypeLabel(log.sync_type)}</span>
                  <span className={log.status === "success" ? "log-ok" : "log-err"}>{log.status === "success" ? "успех" : "ошибка"}</span>
                </div>
                <div className="item-meta">{formatStamp(log.created_at)} • {log.items_processed}</div>
                {log.details && <div className="item-meta">{log.details}</div>}
              </div>
            ))}
            {status && logs.length === 0 && <div className="item-meta">Операций пока не было.</div>}
          </div>
        )}
      </Panel>

      <Panel id="inbox" icon="✨" title="Gemini → Google Drive" hint={inboxSummary} open={open.has("inbox")} onToggle={() => toggle("inbox")}>
        {reportFor("inbox")}
        <div className="detail-box">
          Пишите или шлите фото своему Gem в приложении Gemini — он ответит заметкой с маркером <b>ANEMOBOOK_IMPORT</b> и JSON. Под ответом нажмите{" "}
          <b>«Поделиться» → «Экспорт в Документы»</b>: документ ляжет на ваш Google Диск. Раз в час (в :15) сервер находит такие документы и файлы в папке{" "}
          <b>«AnemoBook Inbox»</b>, записывает еду в журнал и отправляет документ в корзину. Неразобранные файлы остаются на месте, ошибка — в журнале событий.
        </div>
        <div className="sys-row"><span>Последняя проверка</span><span>{status?.drive.inbox.checked_at ? formatStamp(status.drive.inbox.checked_at) : "ещё не было"}</span></div>
        <div className="sys-row"><span>Импортировано с запуска сервера</span><span>{status?.drive.inbox.imported_total ?? 0}</span></div>
        {status?.drive.inbox.error && <div className="field-error">{status.drive.inbox.error}</div>}
        <button type="button" className="btn-primary wide" disabled={busy !== "" || devMode || !status?.drive.enabled} onClick={() => void checkInbox()}>
          {busy === "inbox" ? "Проверяю Drive…" : "Проверить сейчас"}
        </button>
        <div className="sub-title">Инструкция для Gem</div>
        <div className="item-meta">gemini.google.com → Gems → «Новый Gem» → вставьте текст в «Инструкции».</div>
        <div className="code-box gem-box">{GEM_INSTRUCTION}</div>
        <button type="button" className="btn-sm wide" onClick={() => void copyInstruction()}>📋 Скопировать инструкцию</button>
      </Panel>

      <Panel id="import" icon="📥" title="Импорт JSON" hint={status?.last_import_at ? `последний ${formatStamp(status.last_import_at)}` : "файл или вставка текста"} open={open.has("import")} onToggle={() => toggle("import")}>
        {reportFor("import")}
        <label
          className={`drop-zone${dragOver ? " over" : ""}`}
          onDragOver={(event) => {
            event.preventDefault();
            setDragOver(true);
          }}
          onDragLeave={() => setDragOver(false)}
          onDrop={onDrop}
        >
          <span className="drop-ico"><Icon name="json" size={22} /></span>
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
        <textarea className="form-input json-area" value={jsonPaste} onChange={(event) => setJsonPaste(event.target.value)} placeholder="…или вставьте JSON сюда" />
        {jsonPaste.trim() && (
          <button type="button" className="btn-primary wide" disabled={busy !== ""} onClick={() => void importDocuments([{ name: "Вставка", body: jsonPaste }])}>
            {busy === "import" ? "Записываю…" : "Записать в базу"}
          </button>
        )}
        <button type="button" className="fold-btn" onClick={() => setShowFormat(!showFormat)}>
          {showFormat ? "Скрыть формат" : "Какой формат файла?"}
        </button>
        {showFormat && (
          <div className="detail-box">
            Один объект, массив объектов или <b>{'{"entries": [...]}'}</b>. Обязательны <b>recorded_at</b>, <b>entry_type</b> (food / drink),{" "}
            <b>item_name</b> и <b>calories</b>. Если <b>id</b> не указан, он будет создан из времени. Повторный импорт того же файла обновляет записи, а не
            дублирует их. Для напитков <b>grams_est</b> — это миллилитры, а в гидратацию идёт <b>water_ml</b> (если не указан — объём минус БЖУ).
            <div className="code-box">{SAMPLE}</div>
          </div>
        )}
      </Panel>

      <div className="group-title">Приложение</div>
      <Panel id="network" icon="🌐" title="Сеть: прокси" hint={networkHint(net)} open={open.has("network")} onToggle={() => toggle("network")}>
        <NetworkSettings net={net} setNet={setNet} toast={toast} onChanged={() => void checkServices()} />
      </Panel>
      <Panel id="telegram" icon="✈️" title="Telegram-бот" hint={net?.telegram ? "отчёт в 00:00, если сервер включён" : "не настроен на сервере"} open={open.has("telegram")} onToggle={() => toggle("telegram")}>
        {reportFor("telegram")}
        <div className="item-meta subtle">
          Бот записывает еду из текста, фото и голосовых — как чат, и подскажет, что ещё поесть сегодня. Отвечает, пока сервер включён. В 00:00 он
          присылает отчёт за прошедшие сутки, если сервер в это время работает; напоминаний днём нет.
        </div>
        <button type="button" className="btn-outline wide" disabled={busy !== "" || !net?.telegram} onClick={() => void sendTelegramReport()}>
          {busy === "telegram" ? "Отправляю…" : "Отправить отчёт за вчера"}
        </button>
      </Panel>
      <button type="button" className="panel panel-link" onClick={() => setShowLogs(true)}>
        <span className="panel-head">
          <span className="panel-ico">📜</span>
          <span className="panel-text">
            <span className="panel-title">Журнал событий</span>
            <span className="panel-hint">приложение, Gemini и прокси — понятным языком</span>
          </span>
          {logErrors > 0 && <span className="logs-badge">{logErrors}</span>}
          <span className="acc-chevron side"><Icon name="chevron" size={16} /></span>
        </span>
      </button>

      <Panel id="account" icon="👤" title="Аккаунт" hint={logout ? "вход по логину и паролю" : "вход без пароля"} open={open.has("account")} onToggle={() => toggle("account")}>
        {logout ? (
          <button type="button" className="btn-outline wide" onClick={logout}>Выйти из аккаунта</button>
        ) : (
          <div className="item-meta">Аутентификация отключена на сервере (AUTH_PASSWORD не задан).</div>
        )}
      </Panel>

      <div id="settings-dev" className={`panel switch-panel${devMode ? " on" : ""}`}>
        <div className="panel-head static">
          <span className="panel-ico">🧪</span>
          <span className="panel-text">
            <span className="panel-title">DEV-режим</span>
            <span className="panel-hint">{devMode ? "тестовые данные за месяц, настоящие не тронуты" : "показать тестовые данные вместо настоящих"}</span>
          </span>
          <button type="button" role="switch" aria-checked={devMode} aria-label="DEV-режим" className={`switch${devMode ? " on" : ""}`} onClick={toggleDevMode}>
            <i />
          </button>
        </div>
        {devMode && (
          <div className="panel-body">
            {reportFor("dev")}
            <button type="button" className="btn-outline wide" disabled={busy !== ""} onClick={() => void resetDevData()}>
              {busy === "dev" ? "Пересоздаю…" : "Пересоздать тестовые данные"}
            </button>
          </div>
        )}
      </div>

      {showLogs && (
        <LogsScreen
          onClose={() => {
            setShowLogs(false);
            void loadSystem();
          }}
        />
      )}

      {confirmRestore && (
        <div className="modal-backdrop">
          <div className="modal-card">
            <h3 className="section-title">{RESTORE_TEXT[confirmRestore].title}</h3>
            <p className="modal-text">{RESTORE_TEXT[confirmRestore].text}</p>
            <div className="modal-actions">
              <button
                type="button"
                className="btn-outline wide"
                onClick={() => {
                  setConfirmRestore(null);
                  setRestoreText("");
                }}
              >
                Отмена
              </button>
              <button type="button" className="btn-sm wide danger" onClick={() => runRestore(confirmRestore)}>Восстановить</button>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}

type PanelProps = { id: SettingsSection; icon: string; title: string; hint: string; open: boolean; onToggle: () => void; children: ReactNode };

/** Panel — сворачиваемая секция настроек: иконка, заголовок, краткий статус и тело. */
function Panel({ id, icon, title, hint, open, onToggle, children }: PanelProps) {
  return (
    <div id={`settings-${id}`} className={`panel${open ? " open" : ""}`}>
      <button type="button" className="panel-head" aria-expanded={open} onClick={onToggle}>
        <span className="panel-ico">{icon}</span>
        <span className="panel-text">
          <span className="panel-title">{title}</span>
          <span className="panel-hint">{hint}</span>
        </span>
        <span className="acc-chevron"><Icon name="chevron" size={16} /></span>
      </button>
      {open && <div className="panel-body">{children}</div>}
    </div>
  );
}
