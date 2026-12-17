import { useMemo, useRef, useState } from "react";
import template from "../../src/gloptem/volume/viewer.html?raw";
import twinTemplate from "../../src/gloptem/volume/twin.html?raw";

export type Report = {
  version: 1;
  title: string;
  reference: { bytes: string };
  fields: unknown[];
  simulation?: { strength: string; orientation: string };
};

/** Only take data from the chosen report. Run the bundled renderer in an isolated frame. */
export function VolumeReport({demo}: {demo: () => Promise<Report>}) {
  const picker = useRef<HTMLInputElement>(null);
  const [report, setReport] = useState<Report>();
  const [loading, setLoading] = useState(false);
  const [problem, setProblem] = useState("");
  async function load(file: File) {
    try {
      const text = await file.text();
      const marker = '<script type="application/json" id="volume-data">';
      const start = text.indexOf(marker);
      if (start === -1) throw Error();
      const payload = JSON.parse(text.slice(start + marker.length, text.indexOf("</script>", start)));
      if (payload.version !== 1 || !Array.isArray(payload.fields) || !payload.reference?.bytes) throw Error();
      // Synthetic layers are only available through the explicit demo.
      setReport({version: 1, title: payload.title, fields: payload.fields, reference: payload.reference});
      setProblem("");
    } catch {
      setProblem("Choose an index.html report from gloptem register-3d or demo-3d.");
    }
  }
  async function launch() {
    setProblem("");
    setLoading(true);
    try { setReport(await demo()); }
    catch (e) { setProblem((e as Error).message); }
    finally { setLoading(false); }
  }
  return <>
    <input type="file" hidden accept=".html" ref={picker} onChange={event => {
      const file = event.target.files?.[0];
      if (file) void load(file);
      event.target.value = "";
    }} />
    <div className="row">
      <button disabled={loading} onClick={launch}>
        {loading ? "Registering synthetic specimen…" : "Launch specimen twin demo"}
      </button>
      <button className="link" disabled={loading} onClick={() => picker.current?.click()}>Review 3D registration report</button>
    </div>
    {problem && <p role="alert">{problem}</p>}
    {report && <ReviewDialog report={report} close={() => setReport(undefined)} />}
  </>;
}

export function ReviewDialog({report, close}: {report: Report; close: () => void}) {
  const [twin, setTwin] = useState(!!report.simulation);
  const html = useMemo(() => {
    const data = JSON.stringify(report).replaceAll("<", "\\u003c");
    return twin ? twinTemplate.replace("__TWIN_DATA__", () => data) :
      template.replace("__VOLUME_DATA__", () => data);
  }, [report, twin]);
  return <dialog className="volume-review" ref={node => { if (node && !node.open) node.showModal(); }}
    onClose={close}>
    <div className="row">
      {!report.simulation && <button type="button" onClick={() => setTwin(!twin)}>
        {twin ? "Registration review" : "Specimen twin"}
      </button>}
      <button type="button" onClick={close}>Close report</button>
    </div>
    <iframe key={twin ? "twin" : "review"} aria-label="Volume review" sandbox="allow-scripts allow-downloads" srcDoc={html}/>
  </dialog>;
}
