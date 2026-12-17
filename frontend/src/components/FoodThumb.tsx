import { useState } from "react";
import { Droplets, Utensils } from "lucide-react";
import { photoSrc } from "../format";
import type { EntryType } from "../types";

export function FoodThumb({
  fileId,
  imageUrl,
  name,
  entryType,
  className = "h-16 w-16",
}: {
  fileId?: string | null;
  imageUrl?: string | null;
  name: string;
  entryType: EntryType;
  className?: string;
}) {
  const [failed, setFailed] = useState(false);
  const src = failed ? null : imageUrl || photoSrc(fileId);
  if (!src) {
    const Icon = entryType === "drink" ? Droplets : Utensils;
    return (
      <div className={`grid shrink-0 place-items-center rounded-2xl ${entryType === "drink" ? "bg-water/15 text-water" : "bg-deficit/15 text-deficit"} ${className}`}>
        <Icon size={18} />
      </div>
    );
  }
  return <img src={src} alt={name} className={`shrink-0 rounded-2xl object-cover ${className}`} onError={() => setFailed(true)} />;
}
