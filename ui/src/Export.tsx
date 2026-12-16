import { useState } from "react";
import { useApi } from "./api";

/** Save the whole session as one file. The server builds it (core/bundle.py); `gloptem open <file>` opens it again. */
export function Export({ disabled }: { disabled: boolean }) {
  const base = useApi();
  const [images, setImages] = useState(true);
  const [latest, setLatest] = useState(false);
  const href = `${base}/export?${new URLSearchParams({ previews: String(images), solutions: latest ? "latest" : "all" })}`;
  return (
    <details className="export">
      <summary aria-disabled={disabled}>Export</summary>
      <div className="export-menu">
        <p>
          Saves this session as one file, with every position found so far. Open it again with{" "}
          <code>gloptem open</code>.
        </p>
        <label>
          <input type="checkbox" checked={images} onChange={(e) => setImages(e.target.checked)} />
          Include the images
        </label>
        <label>
          <input type="checkbox" checked={latest} onChange={(e) => setLatest(e.target.checked)} />
          Keep only the latest positions
        </label>
        {disabled ? (
          <button type="button" disabled>Download</button>
        ) : (
          <a className="download" href={href} download>Download</a>
        )}
        <small>Also holds a table of positions, as a CSV, for other programs.</small>
      </div>
    </details>
  );
}
