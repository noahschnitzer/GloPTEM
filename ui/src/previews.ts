import { useEffect, useRef, useState } from "react";
import { useApi } from "./api";

/** Detectors with a preview, by acquisition id, e.g. overview -> ["HAADF", "DF-S", "DF-S_2"]. Rechecked as ids arrive, and as `making`,
 *  the picture being remade, changes. */
export function usePreviewList(ids: string[], making = ""): Map<string, string[]> {
  const base = useApi();
  const [list, setList] = useState(new Map<string, string[]>());
  const key = ids.join(" ");
  useEffect(() => {
    let stale = false;
    fetch(`${base}/previews`)
      .then((r) => (r.ok ? r.json() : {}))
      .then((found: Record<string, string[]>) => stale || setList(new Map(Object.entries(found))))
      .catch(() => undefined); // no previews: outlines are still drawn
    return () => {
      stale = true;
    };
  }, [key, base, making]);
  return list;
}

export interface Levels {
  low: number;
  high: number;
  minimum: number;
  maximum: number;
  gain?: number;
  bias?: number;
}

/** Intensity range of each picture by "id/detector", without loading the pictures. Rechecked as pictures arrive. */
export function useLevels(paths: string[]): Map<string, Levels> {
  const base = useApi();
  const [levels, setLevels] = useState(new Map<string, Levels>());
  const key = paths.join(" ");
  useEffect(() => {
    if (!key) return;
    let stale = false;
    fetch(`${base}/levels`)
      .then((r) => (r.ok ? r.json() : {}))
      .then((found: Record<string, Levels>) => stale || setLevels(new Map(Object.entries(found))))
      .catch(() => undefined); // the loaded pictures bring their own
    return () => {
      stale = true;
    };
  }, [key, base]);
  return levels;
}

export interface Preview {
  bitmap: ImageBitmap;
  levels?: Levels;
}

export const previewUrl = (base: string, id: string, detector: string): string =>
  `${base}/acquisitions/${encodeURIComponent(id)}/preview?detector=${encodeURIComponent(detector)}`;

const KEEP = 150; // pictures; each can take 4 MB of graphics memory

/** Loaded images by "id/detector" (server/CLAUDE.md, Previews). The oldest ones no longer wanted are dropped. */
export function usePreviewImages(wanted: string[]): Map<string, Preview> {
  const base = useApi();
  const [images, setImages] = useState(new Map<string, Preview>());
  const requested = useRef(new Set<string>());
  const key = wanted.join(" ");
  const needed = useRef(new Set<string>());
  needed.current = new Set(wanted);
  useEffect(() => {
    for (const path of wanted) {
      if (requested.current.has(path)) continue;
      requested.current.add(path);
      const [id, detector] = path.split("/");
      fetch(previewUrl(base, id!, detector!) + "&levels=true")
        .then(async (r) => {
          if (!r.ok) throw new Error(String(r.status));
          const header = r.headers.get("X-Levels");
          const levels: Levels | undefined = header ? JSON.parse(header) : undefined;
          const bitmap = await createImageBitmap(await r.blob(), { colorSpaceConversion: "none" });
          setImages((m) => {
            const next = new Map(m).set(path, { bitmap, levels });
            for (const old of m.keys()) {
              if (next.size <= KEEP) break;
              if (needed.current.has(old)) continue;
              next.delete(old);
              requested.current.delete(old);
            }
            return next;
          });
        })
        .catch(() => requested.current.delete(path)); // try again on the next change
    }
  }, [key, base]);
  return images;
}

/** "DF-S_2" -> "DF-S": the detector, without the number core/previews.py adds when a name repeats. */
export const detectorName = (signal: string): string => signal.replace(/_\d+$/, "");

/** "DF-S_2" -> "DF-S 2", as the operator would say it. */
export const signalLabel = (signal: string): string => signal.replace(/_/g, " ");
