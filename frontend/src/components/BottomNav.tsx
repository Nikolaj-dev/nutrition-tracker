import type { Tab } from "../types";

const ITEMS: { tab: Tab; icon: string; label: string }[] = [
  { tab: "journal", icon: "📜", label: "Журнал" },
  { tab: "import", icon: "📥", label: "Импорт" },
  { tab: "analytics", icon: "📊", label: "Аналитика" },
  { tab: "weight", icon: "⚖️", label: "Вес" },
  { tab: "presets", icon: "⚡", label: "Пресеты" },
];

export function BottomNav({ tab, onChange }: { tab: Tab; onChange: (tab: Tab) => void }) {
  return (
    <nav className="bottom-nav">
      {ITEMS.map((item) => (
        <button key={item.tab} type="button" className={`nav-btn${tab === item.tab ? " active" : ""}`} onClick={() => onChange(item.tab)}>
          <span className="nav-ico">{item.icon}</span>
          <span>{item.label}</span>
        </button>
      ))}
    </nav>
  );
}
