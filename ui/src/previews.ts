import { useEffect, useRef, useState } from "react";

/** Signals with a preview, by acquisition id, e.g. overview -> ["0_HAADF", "1_DF-S"]. Rechecked as ids arrive. */
export function usePreviewList(ids: string[]): Map<string, string[]> {
  const [list, setList] = useState(new Map<string, string[]>());
  const key = ids.join(" ");
  useEffect(() => {
    let stale = false;
    fetch("/api/previews")
      .then((r) => (r.ok ? r.json() : {}))
      .then((found: Record<string, string[]>) => stale || setList(new Map(Object.entries(found))))
      .catch(() => undefined); // no previews: outlines are still drawn
    return () => {
      stale = true;
    };
  }, [key]);
  return list;
}

/** Loaded images by "id/signal", each fetched once. */
export function usePreviewImages(wanted: string[]): Map<string, ImageBitmap> {
  const [images, setImages] = useState(new Map<string, ImageBitmap>());
  const requested = useRef(new Set<string>());
  const key = wanted.join(" ");
  useEffect(() => {
    for (const path of wanted) {
      if (requested.current.has(path)) continue;
      requested.current.add(path);
      fetch(`/api/previews/${path.split("/").map(encodeURIComponent).join("/")}.png`)
        .then((r) => (r.ok ? r.blob() : Promise.reject(new Error(`${r.status}`))))
        .then((blob) => createImageBitmap(blob))
        .then((bitmap) => setImages((m) => new Map(m).set(path, bitmap)))
        .catch(() => requested.current.delete(path)); // try again on the next change
    }
  }, [key]);
  return images;
}

/** "1_DF-S" -> "DF-S": the detector, without its channel. */
export const detectorName = (signal: string): string => signal.replace(/^\d+_/, "");

/** "1_DF-S" -> "DF-S 1" when the detector name repeats in `all`, otherwise just "DF-S". */
export function signalLabel(signal: string, all: string[]): string {
  const repeats = all.filter((s) => detectorName(s) === detectorName(signal)).length > 1;
  return repeats ? `${detectorName(signal)} ${signal.split("_")[0]}` : detectorName(signal);
}
