export type EntryType = "food" | "drink";
export type Tab = "journal" | "chat" | "menu" | "analytics" | "weight" | "settings";
export type SettingsSection = "goals" | "import" | "inbox" | "backup" | "server" | "services" | "network" | "telegram" | "account" | "dev";
export type ServerHealth = { status: string; started_at: string; uptime_s: number; server_time: string };

export type AuthState = { enabled: boolean; authenticated: boolean };

export type NetworkState = { use_proxy: boolean; proxy_configured: boolean; direct_gemini: boolean; telegram: boolean; drive: boolean };
export type ServiceId = "gemini" | "proxy" | "telegram" | "drive" | "github" | "iconify";
export type ServiceCheck = { id: ServiceId; name: string; ok: boolean | null; message: string; ms: number | null; without: string };
export type ServicesCheck = { network: NetworkState; services: ServiceCheck[] };

export type Entry = {
  id: string;
  recorded_at: string;
  consumed_date: string;
  entry_type: EntryType;
  item_name: string;
  amount_text: string;
  grams_est: number;
  calories: number;
  calories_dev: number;
  protein: number;
  fat: number;
  carbs: number;
  fiber: number;
  water_ml: number;
};

export type Settings = {
  daily_calorie_target: number;
  calorie_corridor_min: number;
  maintenance_calories: number;
  daily_water_target_ml: number;
  protein_target_g: number;
  fat_target_g: number;
  carbs_target_g: number;
  fiber_target_g: number;
  current_weight_kg: number;
  updated_at: string;
  basis: NormsBasis;
};

export type NormsBasis = {
  height_cm: number;
  age: number;
  sex: "male" | "female";
  activity: number;
  weight_kg: number;
  bmr: number;
  protein_g_per_kg: number;
  fat_share: number;
  water_ml_per_kg: number;
};

export type Dashboard = {
  date: string;
  targets: Settings;
  eaten_calories: number;
  calories_dev: number;
  remaining_calories: number;
  percent: number;
  in_norm: boolean;
  streak: number;
  best_streak: number;
  protein: number;
  fat: number;
  carbs: number;
  fiber: number;
  drinks_ml: number;
  water_extra_ml: number;
  liquid_ml: number;
  liquid_percent: number;
  entries: Entry[];
};

export type HistoryPoint = {
  date: string;
  calories: number;
  calories_dev: number;
  protein: number;
  fat: number;
  carbs: number;
  fiber: number;
  liquid_ml: number;
  target: number;
  in_deficit: boolean;
  in_norm: boolean;
  logged: boolean;
};

export type History = {
  days: number;
  target: number;
  calorie_corridor_min: number;
  water_target_ml: number;
  points: HistoryPoint[];
  average_calories: number;
  norm_days: number;
  cumulative_dev: number;
  cumulative_deficit_kcal: number;
  fat_equivalent_kg: number;
  green_days_percent: number;
  logged_days: number;
};

export type MonthDay = { date: string; calories: number; in_norm: boolean };
export type Month = { month: string; days: MonthDay[] };

export type Weight = { date: string; weight_kg: number };

export type Dish = {
  id: number;
  name: string;
  entry_type: EntryType;
  amount_text: string;
  grams_est: number;
  calories: number;
  calories_dev: number;
  protein: number;
  fat: number;
  carbs: number;
  fiber: number;
  water_ml?: number | null;
  section?: string;
};

export type DishDraft = Omit<Dish, "id">;

export type JournalFood = DishDraft & { key: string; uses: number; last_date: string; calories_known?: boolean };

export type Product = {
  id: number;
  name: string;
  entry_type: EntryType;
  aliases: string[];
  image_source: "" | "icon" | "user" | "removed";
  image_ref: string;
  uses: number;
  last_date: string | null;
};

export type PhotoUpload = { mime_type: "image/jpeg"; data: string };

export type EntryDraft = Omit<Entry, "id" | "recorded_at" | "consumed_date" | "water_ml"> & {
  recorded_at: string;
  consumed_date: string;
  water_ml?: number | null;
  client_id?: string;
};

export type SyncLog = {
  id: number;
  sync_type: string;
  status: string;
  items_processed: number;
  details: string;
  created_at: string;
};

export type SyncStatus = {
  last_import_at: string | null;
  last_import_status: string | null;
  last_backup_at: string | null;
  last_backup_status: string;
  backup_available: boolean;
  mirrored_days: number | null;
  entries_count: number;
  recent_logs: SyncLog[];
  drive: DriveStatus;
  github: GithubStatus;
};

export type GithubStatus = { enabled: boolean; last_success_at: string | null; last_error: string; pending_days: number; repo: string };

export type InboxStatus = { checked_at: string | null; error: string; imported_total: number };

export type DriveStatus = { enabled: boolean; last_success_at: string | null; last_error: string; pending_days: number; inbox: InboxStatus };

export type ChatItem = Pick<Entry, "id" | "entry_type" | "item_name" | "amount_text" | "calories" | "calories_dev"> & {
  source?: "menu" | "preset" | "estimate" | "adjusted";
};

export type ChatMessage = {
  id: number;
  role: "user" | "bot";
  text: string;
  has_photo: boolean;
  date: string;
  items: ChatItem[];
  created_at: string;
};

export type LogSource = "app" | "gemini" | "proxy";
export type LogLevel = "info" | "warning" | "error";
export type LogValue = string | number | boolean | null | LogValue[] | { [key: string]: LogValue };

export type LogItem = {
  id: number;
  created_at: string;
  source: LogSource;
  level: LogLevel;
  title: string;
  message: string;
  details: [string, LogValue][];
  duration_ms: number | null;
};

export type LogSummary = {
  total: number;
  errors: number;
  warnings: number;
  avg_ms: number | null;
  last_at: string | null;
  tokens?: number;
  model?: string;
  configured?: boolean;
  avg_overhead_ms?: number | null;
  region?: string | null;
  last_ok?: boolean | null;
  enabled?: boolean;
  url?: string;
};

export type LogPage = { items: LogItem[]; has_more: boolean; summary: LogSummary; badges: Record<LogSource, number> };

export type ConnectionCheck = { ok: boolean; status?: number; elapsed_ms?: number; message: string };

export type ChatSend = { text: string; date: string; image: { mime_type: string; data: string } | null };

export type SyncAction = {
  status: string;
  items_processed: number;
  details: string;
};

export type ImportResult = SyncAction & {
  dates: string[];
  backup_status: string;
  backup_details: string;
};
