import { useEffect, useState } from "react";
import { iconFor } from "../format";
import type { EntryType } from "../types";

const CHANGED = "product-photos-changed";
let photoEpoch = 0;
const missingPhotos = new Set<string>();

/** refreshPhotos — после загрузки, поиска или удаления фото увеличивает эпоху URL и просит все миниатюры перезагрузиться. */
export function refreshPhotos(): void {
  photoEpoch += 1;
  missingPhotos.clear();
  window.dispatchEvent(new Event(CHANGED));
}

/** photoUrl — адрес картинки продукта; параметр v сбрасывает кэш браузера после refreshPhotos. */
export function photoUrl(name: string): string {
  return `/api/products/image?name=${encodeURIComponent(name)}&v=${photoEpoch}`;
}

type Props = { name: string; type: EntryType; size?: number; className?: string };

/** ProductThumb — миниатюра продукта: фото с сервера, а пока его нет — эмодзи по названию. */
export function ProductThumb({ name, type, size = 38, className = "" }: Props) {
  const [version, setVersion] = useState(photoEpoch);
  const [state, setState] = useState<"loading" | "ok" | "none">(() => (missingPhotos.has(name) ? "none" : "loading"));

  useEffect(() => {
    /** update — картинку продукта сменили: перечитываем её по новому номеру версии. */
    const update = () => setVersion(photoEpoch);
    window.addEventListener(CHANGED, update);
    return () => window.removeEventListener(CHANGED, update);
  }, []);

  useEffect(() => setState(missingPhotos.has(name) ? "none" : "loading"), [name, version]);

  return (
    <span className={`thumb ${state === "ok" ? "has-photo" : ""} ${className}`} style={{ width: size, height: size, fontSize: Math.round(size * 0.52) }}>
      {state !== "ok" && <span aria-hidden="true">{iconFor(name, type)}</span>}
      {state !== "none" && (
        <img
          key={`${name}|${version}`}
          src={photoUrl(name)}
          alt=""
          loading="lazy"
          decoding="async"
          onLoad={() => setState("ok")}
          onError={() => {
            missingPhotos.add(name);
            setState("none");
          }}
        />
      )}
    </span>
  );
}
