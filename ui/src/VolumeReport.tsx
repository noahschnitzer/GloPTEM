import { useRef, useState } from "react";
import template from "../../src/gloptem/volume/viewer.html?raw";

/** Only take data from the chosen report. Run the bundled renderer in an isolated frame. */
export function VolumeReport() {
  const picker = useRef<HTMLInputElement>(null);
  const [html, setHtml] = useState("");
  const [problem, setProblem] = useState("");
  async function load(file: File) {
    try {
      const text = await file.text();
      const marker = '<script type="application/json" id="volume-data">';
      const start = text.indexOf(marker);
      if (start === -1) throw Error();
      const payload = JSON.parse(text.slice(start + marker.length, text.indexOf("</script>", start)));
      if (payload.version !== 1 || !payload.fields?.length || !payload.reference?.bytes) throw Error();
      setHtml(reviewHtml(payload));
      setProblem("");
    } catch {
      setProblem("Choose an index.html report from gloptem register-3d or demo-3d.");
    }
  }
  return <>
    <input type="file" hidden accept=".html" ref={picker} onChange={event => {
      const file = event.target.files?.[0];
      if (file) void load(file);
      event.target.value = "";
    }} />
    <button className="link" onClick={() => picker.current?.click()}>Review 3D registration report</button>
    {problem && <p role="alert">{problem}</p>}
    {html && <ReviewDialog html={html} close={() => setHtml("")} />}
  </>;
}

export function reviewHtml(payload: unknown) {
  const data = JSON.stringify(payload).replaceAll("<", "\\u003c");
  return template.replace("__VOLUME_DATA__", () => data);
}

export function ReviewDialog({html, close}: {html: string; close: () => void}) {
  return <dialog className="volume-review" ref={node => { if (node && !node.open) node.showModal(); }}
    onClose={close}>
    <button type="button" onClick={close}>Close report</button>
    <iframe aria-label="Volume review" sandbox="allow-scripts" srcDoc={html}/>
  </dialog>;
}
