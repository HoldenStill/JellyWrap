import { useState } from "react";
import { Disc3 } from "lucide-react";

interface Props {
  cacheKey: string | null | undefined;
  alt: string;
  className?: string;
}

export function ArtImage({ cacheKey, alt, className = "w-12 h-12 rounded-lg" }: Props) {
  const [failed, setFailed] = useState(false);

  if (!cacheKey || failed) {
    return (
      <div
        className={`${className} bg-surface-800 border border-zinc-800 flex items-center justify-center shrink-0 text-zinc-500`}
        aria-label={alt}
      >
        <Disc3 className="w-5 h-5" />
      </div>
    );
  }

  return (
    <img
      src={`api/art/${cacheKey}`}
      alt={alt}
      onError={() => setFailed(true)}
      className={`${className} object-cover shrink-0 bg-surface-800`}
      loading="lazy"
    />
  );
}
