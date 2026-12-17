import { useEffect, useState } from "react";
import { FoodThumb } from "./FoodThumb";
import { useData } from "../dev/DevMode";
import { formatNumber, macrosLabel, per100Label, timesLabel } from "../format";
import type { Product } from "../types";

export function ProductsView() {
  const api = useData();
  const [products, setProducts] = useState<Product[] | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    setError("");
    api
      .getProducts()
      .then((catalog) => {
        if (active) setProducts(catalog.products);
      })
      .catch((reason: unknown) => {
        if (active) setError(reason instanceof Error ? reason.message : "Не удалось загрузить продукты");
      });
    return () => {
      active = false;
    };
  }, [api]);

  return (
    <section className="space-y-4">
      <div>
        <h1 className="text-2xl font-extrabold">Чаще всего ем</h1>
        <p className="mt-1 text-sm text-slate-400">Продукты из записей, с фото и калорийностью</p>
      </div>
      {error && <p className="rounded-2xl border border-over/40 bg-over/10 px-3 py-2 text-sm text-red-200">{error}</p>}
      {products && products.length === 0 && (
        <p className="rounded-2xl border border-dashed border-white/15 px-4 py-6 text-center text-sm text-slate-400">
          Пока пусто. Список соберётся из записей.
        </p>
      )}
      <div className="space-y-2">
        {products?.map((product) => {
          const nutrition = product.per_100 ?? product.latest;
          const portion = product.latest.amount_text || `${formatNumber(product.latest.grams_est, 0)} ${product.entry_type === "drink" ? "мл" : "г"}`;
          return (
            <article key={`${product.entry_type}:${product.item_name}`} className="flex items-start gap-3 rounded-2xl border border-white/10 bg-slate-900/80 p-3 backdrop-blur-md">
              <FoodThumb fileId={product.photo_file_id} imageUrl={product.image_url} name={product.item_name} entryType={product.entry_type} className="h-20 w-20" />
              <div className="min-w-0 flex-1">
                <div className="flex items-start justify-between gap-2">
                  <h2 className="truncate font-semibold">{product.item_name}</h2>
                  <span className="shrink-0 text-xs text-slate-400">{timesLabel(product.times_eaten)}</span>
                </div>
                <div className="mt-1 text-sm font-bold">
                  {formatNumber(nutrition.calories, 0)} ккал{" "}
                  <span className="font-medium text-slate-400">{product.per_100 ? per100Label(product.entry_type) : "за порцию"}</span>
                </div>
                <div className="text-xs text-slate-300">{macrosLabel(nutrition.protein, nutrition.fat, nutrition.carbs)}</div>
                <div className="mt-1 text-xs text-slate-500">
                  Последний раз {portion} · {formatNumber(product.latest.calories, 0)} ккал
                </div>
              </div>
            </article>
          );
        })}
      </div>
    </section>
  );
}
