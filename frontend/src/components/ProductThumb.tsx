import { useEffect, useState } from "react";
import { iconFor } from "../format";
import type { EntryType } from "../types";

const CHANGED = "product-photos-changed";
let epoch = 0;

export function refreshPhotos(): void {
  epoch += 1;
  window.dispatchEvent(new Event(CHANGED));
}

export function photoUrl(name: string): string {
  return `/api/products/image?name=${encodeURIComponent(name)}&v=${epoch}`;
}

type Props = { name: string; type: EntryType; size?: number; className?: string };

export function ProductThumb({ name, type, size = 38, className = "" }: Props) {
  const [version, setVersion] = useState(epoch);
  const [state, setState] = useState<"loading" | "ok" | "none">("loading");

  useEffect(() => {
    const update = () => setVersion(epoch);
    window.addEventListener(CHANGED, update);
    return () => window.removeEventListener(CHANGED, update);
  }, []);

  useEffect(() => setState("loading"), [name, version]);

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
          onError={() => setState("none")}
        />
      )}
    </span>
  );
}
