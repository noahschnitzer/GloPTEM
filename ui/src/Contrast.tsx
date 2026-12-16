import { BitmapLayer } from "@deck.gl/layers";
import { useState } from "react";
import type { Range } from "./autoContrast";
import { type Preview, useLevels } from "./previews";
import "./contrast.css";

// For packed previews the normalized intensity is (256*R + G)/257.
// Legacy greyscale images have R=G, so this also gives their original shade.
const levelsModule = {
  name: "levels",
  fs: "layout(std140) uniform levelsUniforms {\n float slope;\n float offset;\n} levels;",
  uniformTypes: { slope: "f32", offset: "f32" },
  inject: {
    "fs:DECKGL_FILTER_COLOR": `
      float grey = dot(color.rg, vec2(256., 1.)) / 257.;
      color.rgb = vec3(clamp(grey * levels.slope + levels.offset, 0., 1.));
    `,
  },
};

export class ContrastLayer extends BitmapLayer<{ slope: number; offset: number }> {
  static layerName = "ContrastLayer";
  getShaders() {
    const shaders = super.getShaders();
    return { ...shaders, modules: [...shaders.modules, levelsModule] };
  }
  draw(opts: Parameters<BitmapLayer["draw"]>[0]) {
    const { slope, offset } = this.props;
    this.state.model?.shaderInputs.setProps({ levels: { slope, offset } });
    super.draw(opts);
  }
}

/** What ContrastLayer needs to show `low` as black and `high` as white, before gain and brightness (in percent). */
export function shade({ minimum, maximum }: { minimum: number; maximum: number }, low: number, high: number, gain: number, brightness: number) {
  const width = high > low ? high - low : 1;
  return {
    slope: ((maximum - minimum) * gain) / width,
    offset: ((minimum - low) / width - 0.5) * gain + 0.5 + brightness / 100,
  };
}

type Mode = "auto" | "detector" | "global";
type Adjustment = { gain: number; brightness: number };
const neutral = { gain: 1, brightness: 0 };

export function useContrast(paths: string[], images: Map<string, Preview>, selected?: string, follow?: Range) {
  const [mode, setMode] = useState<Mode>("global");
  const recorded = useLevels(paths);
  const levelsOf = (path: string) => images.get(path)?.levels ?? recorded.get(path);
  const [all, setAll] = useState(neutral);
  const [local, setLocal] = useState(new Map<string, Adjustment>());
  const [individual, setIndividual] = useState(false);
  const selectedImage = selected ? images.get(selected) : undefined;
  const settings = selectedImage?.levels;
  const own = individual && selectedImage && selected ? selected : undefined;
  const adjustment = own ? local.get(own) ?? neutral : all;
  const change = (value: Adjustment) => {
    if (own) setLocal((previous) => new Map(previous).set(own, value));
    else setAll(value);
  };

  // Missing metadata never establishes that two detector settings are equal.
  const group = (path: string) => {
    const levels = levelsOf(path);
    if (mode === "global" && levels) return "global";
    if (mode === "detector" && levels?.gain != null && levels.bias != null)
      return JSON.stringify([path.split("/")[1], levels.gain, levels.bias]);
    return path;
  };
  const ranges = new Map<string, { low: number; high: number }>();
  for (const path of paths) {
    const levels = levelsOf(path);
    if (!levels) continue;
    const key = group(path);
    const previous = ranges.get(key) ?? levels;
    ranges.set(key, { low: Math.min(previous.low, levels.low), high: Math.max(previous.high, levels.high) });
  }
  function transform(path: string) {
    // An older preview has shades of its own, so it can neither give nor take a shared range.
    const followed = follow && (follow.shared ? levelsOf(path) : follow.path === path) ? follow : undefined;
    const { low, high } = followed ?? ranges.get(group(path)) ?? { low: 0, high: 1 };
    const detail = local.get(path) ?? neutral;
    const range = images.get(path)?.levels ?? { minimum: 0, maximum: 1 };
    return shade(range, low, high, all.gain * detail.gain, all.brightness * detail.gain + detail.brightness);
  }

  const controls = (
    <details className="contrast">
      <summary>Contrast</summary>
      <div>
        <label>Scale
          <select value={mode} disabled={!!follow} onChange={(e) => setMode(e.target.value as Mode)}>
            <option value="global">Global</option>
            <option value="detector">Detector + gain + bias</option>
            <option value="auto">Per image</option>
          </select>
        </label>
        {follow && <small>Auto contrast is on: the range comes from what you can see of {follow.name}.</small>}
        {mode === "detector" && <small>Images missing gain or bias keep their own scale.</small>}
        {mode !== "auto" && paths.some((p) => images.has(p) && !images.get(p)?.levels) &&
          <small>Older previews need reimporting to share a scale.</small>}
        {selectedImage && <small>{selected!.split("/")[1]} · Recorded gain {settings?.gain ?? "unknown"} · Bias {settings?.bias ?? "unknown"}</small>}
        <label>Adjust
          <select disabled={!selectedImage} value={own ? "selected" : "all"} onChange={(e) => setIndividual(e.target.value === "selected")}>
            <option value="all">Whole map</option>
            <option value="selected">Selected signal</option>
          </select>
        </label>
        <label>Display gain <span>{adjustment.gain.toFixed(2)}×</span>
          <input aria-label="Display gain" type="range" min="0.1" max="8" step="0.05" value={adjustment.gain}
            onChange={(e) => change({ ...adjustment, gain: e.target.valueAsNumber })} />
        </label>
        <label>Brightness <span>{adjustment.brightness}%</span>
          <input aria-label="Brightness" type="range" min="-100" max="100" value={adjustment.brightness}
            onChange={(e) => change({ ...adjustment, brightness: e.target.valueAsNumber })} />
        </label>
        <button onClick={() => { change(neutral); if (!own) setLocal(new Map()); }}>
          {own ? "Reset selected signal" : "Reset all adjustments"}
        </button>
      </div>
    </details>
  );
  return { controls, transform };
}
