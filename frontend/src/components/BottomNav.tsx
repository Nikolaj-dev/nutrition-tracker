import type { Tab } from "../types";
import { Icon, type IconName } from "./Icons";

const ITEMS: { tab: Tab; icon: IconName; label: string }[] = [
  { tab: "journal", icon: "journal", label: "Журнал" },
  { tab: "presets", icon: "presets", label: "Пресеты" },
  { tab: "analytics", icon: "analytics", label: "Аналитика" },
  { tab: "weight", icon: "weight", label: "Вес" },
  { tab: "settings", icon: "settings", label: "Настройки" },
];

/** BottomNav — нижняя панель вкладок. Подсвечивает текущую и сообщает родителю о выборе. */
export function BottomNav({ tab, onChange }: { tab: Tab; onChange: (tab: Tab) => void }) {
  return (
    <nav className="bottom-nav">
      {ITEMS.map((item) => (
        <button key={item.tab} type="button" className={`nav-btn${tab === item.tab ? " active" : ""}`} onClick={() => onChange(item.tab)}>
          <Icon name={item.icon} size={20} />
          <span>{item.label}</span>
        </button>
      ))}
    </nav>
  );
}
