import { useEffect, useMemo, useState } from "react";
import { api, messageOf } from "../api";
import { dayMonth } from "../format";
import { compressPhoto } from "../photo";
import type { JournalFood, Product } from "../types";
import { Icon } from "./Icons";
import { NutritionForm, type Nutrition } from "./NutritionForm";
import { ProductThumb, refreshPhotos } from "./ProductThumb";
import { Sheet } from "./Sheet";

const PHOTO_SIDE = 640;
const PHOTO_QUALITY = 0.85;

type Props = {
  food: JournalFood;
  onClose: () => void;
  onPin: (value: Nutrition) => Promise<void>;
  onChanged: (message: string) => void;
  toast: (message: string) => void;
};

/** words — значимые слова названия продукта (длиннее двух букв, ё=е). Нужны, чтобы похожие дубли всплывали в списке слияния. */
function words(name: string): Set<string> {
  return new Set(name.toLowerCase().replace(/ё/g, "е").split(/[^\p{L}\p{N}%]+/u).filter((word) => word.length > 2));
}

/** ProductSheet — карточка продукта из журнала: фото, переименование, слияние дублей и закрепление как пресет. */
export function ProductSheet({ food, onClose, onPin, onChanged, toast }: Props) {
  const [products, setProducts] = useState<Product[] | null>(null);
  const [name, setName] = useState(food.name);
  const [picked, setPicked] = useState<number[]>([]);
  const [query, setQuery] = useState("");
  const [busy, setBusy] = useState("");

  /** load — каталог продуктов с сервера; ошибку показывает тостом. */
  async function load() {
    try {
      setProducts((await api.products()).products);
    } catch (reason) {
      toast(messageOf(reason, "Не удалось загрузить каталог"));
    }
  }

  useEffect(() => {
    void load();
  }, []);

  const product = products?.find((item) => item.name === food.name) ?? null;
  const others = useMemo(() => {
    if (!products || !product) return [];
    const currentWords = words(product.name);
    /** similar — есть ли общее слово в названиях, чтобы дубли шли выше остальных. */
    const similar = (item: Product) => [...words(item.name)].some((word) => currentWords.has(word));
    const needle = query.trim().toLowerCase();
    return products
      .filter((item) => item.id !== product.id && (!needle || item.name.toLowerCase().includes(needle)))
      .sort((a, b) => Number(similar(b)) - Number(similar(a)) || b.uses - a.uses);
  }, [products, product, query]);

  /** run — общая обёртка действий карточки: ставит busy, показывает тост успеха или ошибки. */
  async function run(label: string, action: () => Promise<string | void>) {
    setBusy(label);
    try {
      const message = await action();
      if (message) toast(message);
    } catch (reason) {
      toast(messageOf(reason, "Не получилось"));
    } finally {
      setBusy("");
    }
  }

  /** upload — своё фото продукта: сжимает выбранный файл, шлёт JPEG и обновляет миниатюры. */
  const upload = (files: FileList | null) =>
    run("upload", async () => {
      const file = files?.[0];
      if (!file) return;
      const photo = await compressPhoto(file, PHOTO_SIDE, PHOTO_QUALITY);
      await api.productPhotoUpload(food.name, { mime_type: "image/jpeg", data: photo.data });
      refreshPhotos();
      await load();
      return "Фото сохранено";
    });

  /** search — просит сервер подобрать иконку через Gemini и перезагружает каталог. */
  const search = () =>
    run("search", async () => {
      const result = await api.productPhotoSearch(food.name);
      refreshPhotos();
      await load();
      return result.found ? "Картинка подобрана" : "Gemini сейчас недоступен — попробуйте позже";
    });

  /** removePhoto — убирает картинку продукта и обновляет миниатюры. */
  const removePhoto = () =>
    run("delete", async () => {
      await api.productPhotoDelete(food.name);
      refreshPhotos();
      await load();
      return "Фото удалено";
    });

  /** rename — сохраняет новое имя продукта; записи журнала обновляет сервер. */
  const rename = () =>
    run("rename", async () => {
      if (!product) return;
      const result = await api.productRename(product.id, name);
      onChanged(`Переименовано в «${result.name}»${result.days ? `, записей обновлено за ${result.days} дн.` : ""}`);
    });

  /** merge — сливает отмеченные дубли в текущий продукт. */
  const merge = () =>
    run("merge", async () => {
      if (!product || picked.length === 0) return;
      const result = await api.productsMerge(product.id, picked);
      refreshPhotos();
      onChanged(`Объединено в «${result.name}»: ${result.merged} шт.`);
    });

  const photoNote =
    product?.image_source === "user"
      ? "Ваше фото"
      : product?.image_source === "icon"
        ? product.image_ref.startsWith("iconito:")
          ? "Иконку Iconito Food подобрал Gemini"
          : "Иконку Noto Emoji подобрал Gemini"
        : product?.image_source === "removed"
          ? "Картинка убрана"
          : "Картинка подбирается…";
  const hasPhoto = product?.image_source === "icon" || product?.image_source === "user";

  return (
    <Sheet title="Продукт" onClose={onClose}>
      <div className="product-head">
        <ProductThumb name={food.name} type={food.entry_type} size={88} className="big" />
        <div className="product-head-text">
          <div className="product-title">{food.name}</div>
          <div className="item-meta">
            {product ? `Записей: ${product.uses}${product.last_date ? ` · последний раз ${dayMonth(product.last_date)}` : ""}` : "…"}
          </div>
          <div className="item-meta subtle">
            {photoNote}
          </div>
          {product && product.aliases.length > 0 && <div className="item-meta subtle">Также: {product.aliases.join(", ")}</div>}
        </div>
      </div>

      {product && (
        <div className="product-actions">
          <label className={`btn-sm${busy === "upload" ? " busy" : ""}`}>
            📷 Своё фото
            <input
              type="file"
              accept="image/*"
              style={{ display: "none" }}
              disabled={busy !== ""}
              onChange={(event) => {
                void upload(event.target.files);
                event.target.value = "";
              }}
            />
          </label>
          {product.image_source !== "user" && (
            <button type="button" className="btn-sm" disabled={busy !== ""} onClick={() => void search()}>
              {busy === "search" ? "Ищу…" : "🎨 Подобрать картинку"}
            </button>
          )}
          {hasPhoto && (
            <button type="button" className="btn-sm" disabled={busy !== ""} onClick={() => void removePhoto()}>
              Убрать картинку
            </button>
          )}
        </div>
      )}

      {product && (
        <>
          <div className="group-title">Название</div>
          <div className="form-row">
            <input className="form-input" value={name} maxLength={300} onChange={(event) => setName(event.target.value)} />
            <button type="button" className="btn-sm" disabled={busy !== "" || !name.trim() || name.trim() === product.name} onClick={() => void rename()}>
              Сохранить
            </button>
          </div>

          <div className="group-title">
            Это тот же продукт? <span>отметьте дубли — они станут «{product.name}»</span>
          </div>
          {others.length > 6 && (
            <label className="search-field">
              <Icon name="search" size={16} />
              <input className="form-input" placeholder="Поиск по каталогу" value={query} onChange={(event) => setQuery(event.target.value)} />
            </label>
          )}
          <div className="merge-list">
            {others.length === 0 && <div className="item-meta">Других продуктов в каталоге нет</div>}
            {others.slice(0, 30).map((item) => {
              const checked = picked.includes(item.id);
              return (
                <label key={item.id} className={`merge-row${checked ? " checked" : ""}`}>
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={() => setPicked((current) => (checked ? current.filter((id) => id !== item.id) : [...current, item.id]))}
                  />
                  <ProductThumb name={item.name} type={item.entry_type} size={30} />
                  <span className="merge-name">{item.name}</span>
                  <span className="item-meta">×{item.uses}</span>
                </label>
              );
            })}
          </div>
          {picked.length > 0 && (
            <button type="button" className="btn-primary wide" disabled={busy !== ""} onClick={() => void merge()}>
              {busy === "merge" ? "Объединяю…" : `Объединить ${picked.length} в «${product.name}»`}
            </button>
          )}
        </>
      )}

      <div className="group-title">Закрепить как пресет</div>
      <NutritionForm initial={food} withTime={false} submitLabel="Сохранить в мои пресеты" onSubmit={onPin} />
    </Sheet>
  );
}
