export type Zone = "deficit" | "warning" | "over";
export type EntryType = "food" | "drink";
export type Tab = "today" | "dynamics" | "products" | "system";

export type Entry = {
  id: string;
  recorded_at: string;
  consumed_date: string;
  entry_type: EntryType;
  item_name: string;
  amount_text: string;
  grams_est: number;
  calories: number;
  protein: number;
  fat: number;
  carbs: number;
  photo_file_id?: string | null;
  image_url?: string | null;
};

export type Settings = {
  daily_calorie_target: number;
  maintenance_calories: number;
  daily_water_target_ml: number;
  current_weight_kg: number;
  updated_at: string;
};

export type Dashboard = {
  date: string;
  eaten_calories: number;
  remaining_calories: number;
  percent: number;
  zone: Zone;
  targets: Settings;
  protein: number;
  fat: number;
  carbs: number;
  liquid_ml: number;
  liquid_percent: number;
  entries: Entry[];
};

export type HistoryPoint = {
  date: string;
  calories: number;
  target: number;
  in_deficit: boolean;
  liquid_ml: number;
};

export type History = {
  days: number;
  target: number;
  water_target_ml: number;
  points: HistoryPoint[];
  average_calories: number;
  cumulative_deficit_kcal: number;
  fat_equivalent_kg: number;
  green_days_percent: number;
  logged_days: number;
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
  last_sync_at: string | null;
  last_sync_status: string | null;
  last_backup_at: string | null;
  last_backup_status: string | null;
  entries_count: number;
  recent_logs: SyncLog[];
};

export type SyncAction = {
  status: string;
  items_processed: number;
  details: string;
};

export type QuickEntry = {
  id: string;
  recorded_at: string;
  entry_type: EntryType;
  item_name: string;
  amount_text: string;
  grams_est: number;
  calories: number;
  protein: number;
  fat: number;
  carbs: number;
  photo: string;
};

export type BulkResult = SyncAction & {
  drive_status: string;
  drive_details: string;
};

export type ProductPortion = {
  amount_text: string;
  grams_est: number;
  calories: number;
  protein: number;
  fat: number;
  carbs: number;
};

export type Product = {
  item_name: string;
  entry_type: EntryType;
  times_eaten: number;
  photo_file_id: string | null;
  image_url?: string | null;
  per_100: { calories: number; protein: number; fat: number; carbs: number } | null;
  latest: ProductPortion;
};

export type ProductCatalog = {
  products: Product[];
};

export type EntryDraft = {
  consumed_date: string;
  entry_type: EntryType;
  item_name: string;
  amount_text: string;
  grams_est: number;
  calories: number;
  protein: number;
  fat: number;
  carbs: number;
};
