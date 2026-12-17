"""Build a portable specimen twin from registered previews and a simulated acquisition log."""

import base64
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from scipy import ndimage as ndi

from gloptem.volume.phantom import generate
from gloptem.volume.pipeline import review


def signal_maps(reference: dict) -> dict:
    """Two dimensionless, projected toy signals. Never applied to user-supplied MRCs."""
    data = np.frombuffer(base64.b64decode(reference["bytes"]), dtype=np.uint8)
    projection = data.reshape(reference["shape"]).astype(float).mean(axis=0)
    y, x = np.indices(projection.shape)
    domains = np.sin(x / 10 + y / 18) + np.cos(y / 8 - x / 16)
    strength = ndi.gaussian_filter(projection, 1.2) + 7 * domains
    orientation = ndi.gaussian_filter(projection, 4) + 12 * np.sin(x / 21 - y / 13)

    def encode(values):
        low, high = np.percentile(values, [2, 98])
        image = np.clip((values - low) * 255 / max(high - low, 1e-8), 0, 255).astype(np.uint8)
        return base64.b64encode(image.tobytes()).decode()

    return {"strength": encode(strength), "orientation": encode(orientation)}


def demo_payload() -> dict:
    """Run registration without passing any ground truth to the matcher or the viewer."""
    with TemporaryDirectory() as directory:
        folder = Path(directory)
        generate(folder)
        result: dict = review(
            folder / "medium.mrc", sorted(folder.glob("field-*.mrc")), "Synthetic specimen", "cpu"
        )
    result["simulation"] = signal_maps(result["reference"])
    return result


def demo(args):
    args.out.mkdir(parents=True, exist_ok=True)
    template = Path(__file__).with_name("twin.html").read_text(encoding="utf-8")
    data = json.dumps(demo_payload(), allow_nan=False).replace("<", r"\u003c")
    path = args.out / "index.html"
    path.write_text(template.replace("__TWIN_DATA__", data), encoding="utf-8")
    print(f"Open {path.resolve().as_uri()}")
