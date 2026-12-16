import { useEffect, useRef, useState } from "react";

/** Detectors with a preview, by acquisition id, e.g. overview -> ["HAADF", "DF-S", "DF-S_2"]. Rechecked as ids arrive. */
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

export const previewUrl = (id: string, detector: string): string =>
  `/api/acquisitions/${encodeURIComponent(id)}/preview?detector=${encodeURIComponent(detector)}`;

/** Loaded images by "id/detector", each fetched once (server/CLAUDE.md, Previews). */
export function usePreviewImages(wanted: string[]): Map<string, ImageBitmap> {
  const [images, setImages] = useState(new Map<string, ImageBitmap>());
  const requested = useRef(new Set<string>());
  const key = wanted.join(" ");
  useEffect(() => {
    for (const path of wanted) {
      if (requested.current.has(path)) continue;
      requested.current.add(path);
      const [id, detector] = path.split("/");
      fetch(previewUrl(id!, detector!))
        .then((r) => (r.ok ? r.blob() : Promise.reject(new Error(`${r.status}`))))
        .then((blob) => createImageBitmap(blob))
        .then((bitmap) => setImages((m) => new Map(m).set(path, bitmap)))
        .catch(() => requested.current.delete(path)); // try again on the next change
    }
  }, [key]);
  return images;
}

/** "DF-S_2" -> "DF-S": the detector, without the number core/previews.py adds when a name repeats. */
export const detectorName = (signal: string): string => signal.replace(/_\d+$/, "");

/** "DF-S_2" -> "DF-S 2", as the operator would say it. */
export const signalLabel = (signal: string): string => signal.replace(/_/g, " ");
