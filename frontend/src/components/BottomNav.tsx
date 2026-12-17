import { BarChart3, Settings, Utensils } from "lucide-react";
import type { Tab } from "../types";

const items: { id: Tab; label: string; icon: typeof Utensils }[] = [
  { id: "today", label: "Сегодня", icon: Utensils },
  { id: "dynamics", label: "Динамика", icon: BarChart3 },
  { id: "system", label: "Система", icon: Settings },
];

export function BottomNav({ tab, onChange }: { tab: Tab; onChange: (tab: Tab) => void }) {
  return (
    <nav className="fixed bottom-0 left-1/2 z-20 w-full max-w-md -translate-x-1/2 border-t border-white/10 bg-ink/90 backdrop-blur-md pb-[env(safe-area-inset-bottom)]">
      <div className="grid grid-cols-3">
        {items.map((item) => {
          const Icon = item.icon;
          const active = tab === item.id;
          return (
            <button
              key={item.id}
              type="button"
              aria-current={active ? "page" : undefined}
              onClick={() => onChange(item.id)}
              className={`flex min-h-16 flex-col items-center justify-center gap-1 text-xs ${active ? "text-deficit" : "text-slate-400"}`}
            >
              <Icon size={22} />
              {item.label}
            </button>
          );
        })}
      </div>
    </nav>
  );
}
