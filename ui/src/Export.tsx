import { useState } from "react";
import { useApi } from "./api";

/** Save the whole session as one file. The server builds it (core/bundle.py); `gloptem open <file>` opens it again. */
export function Export({ disabled }: { disabled: boolean }) {
  const base = useApi();
  const [images, setImages] = useState(false);
  const [latest, setLatest] = useState(false);
  const [saved, setSaved] = useState("");
  const [busy, setBusy] = useState(false);
  async function beside() {
    setBusy(true);
    try {
      const response = await fetch(`${base}/export/beside`, { method: "POST" });
      const answer = await response.json();
      setSaved(response.ok ? `Saved ${answer.path}` : answer.detail);
    } catch {
      setSaved("The server did not answer, so nothing was saved.");
    }
    setBusy(false);
  }
  const href = `${base}/export?${new URLSearchParams({ previews: String(images), solutions: latest ? "latest" : "all" })}`;
  return (
    <details className="export">
      <summary aria-disabled={disabled}>Export</summary>
      <div className="export-menu">
        <p>
          Saves the registration and metadata as one small file. Kept beside the microscope files, it is found when you
          open that folder again, so nothing has to be registered twice.
        </p>
        <button type="button" disabled={disabled || busy} onClick={() => void beside()}>Save beside the data</button>
        {saved && <p role="status">{saved}</p>}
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
