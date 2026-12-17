"""Write full-resolution transforms separately from a portable, downsampled 3D review."""

import base64
import json
from pathlib import Path
from time import perf_counter

import numpy as np

from gloptem.volume.confidence import FEATURES, features, predict
from gloptem.volume.registration import align, backend, load
from gloptem.volume.uncertainty import overlaps, reasons, summary


def preview(grid, limit):
    stride = np.maximum(1, np.ceil(np.array(grid.data.shape) / limit).astype(int))
    data = grid.data[tuple(slice(None, None, int(s)) for s in stride)]
    low, high = np.percentile(data, [0.3, 99.7])
    scaled = np.clip((data - low) * (255 / max(high - low, 1e-10)), 0, 255).astype(np.uint8)
    return dict(
        shape=list(data.shape),
        pitch=(grid.pitch * stride).tolist(),
        bytes=base64.b64encode(scaled.tobytes()).decode(),
    ), np.diag([*stride, 1.0])


def review(
    reference_path: Path, children: list[Path], title: str, device="auto", limit=256, out: Path | None = None
):
    """Build the same review for a raw folder and a portable CLI report."""
    xp = backend(device) if children else np
    parent = load(reference_path, limit)
    reference, scale = preview(parent, 160)
    rows = []
    fields = []
    grids = []
    report = dict(
        reference=str(reference_path),
        backend=xp.__name__,
        stride=parent.stride.tolist(),
        pitch_angstrom_zyx=(parent.pitch / parent.stride).tolist(),
        fields=rows,
    )
    for path in children:
        start = perf_counter()
        child = load(path, limit)
        methods, peak, rival = align(parent, child, xp)
        values = features(parent, child, methods["rigid"])
        score = predict(values)
        passed = score >= 0.8 and (rival is None or peak - rival >= 0.03)
        grids.append((child, methods["rigid"]))
        spread = summary(parent, child, methods["rigid"])
        original = {
            name: (parent.original @ m @ np.linalg.inv(child.original)).tolist()
            for name, m in methods.items()
        }
        row = dict(
            path=str(path),
            methods=original,
            score=score,
            passed=passed,
            peak=peak,
            rival=rival,
            features=dict(zip(FEATURES, values.tolist(), strict=True)),
            seconds=perf_counter() - start,
            **spread,
            stride=child.stride.tolist(),
            shape_voxels=(np.array(child.data.shape) * child.stride).tolist(),
            pitch_angstrom_zyx=(child.pitch / child.stride).tolist(),
        )
        rows.append(row)
        image, step = preview(child, 72)
        fields.append(
            dict(
                name=path.name,
                score=score,
                passed=passed,
                ncc=float(values[0]),
                inside=float(values[5]),
                edge_nm=spread["edge_nm"],
                sigma_nm=spread["sigma_nm"],
                sigma_deg=spread["sigma_deg"],
                image=image,
                methods={name: (np.linalg.inv(scale) @ m @ step).tolist() for name, m in methods.items()},
            )
        )
        if out is None:
            continue
        print(f"{path.name} · {'pass' if passed else 'review'} · score {score:.3f}", flush=True)
        (out / "transforms.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    # Fields that share ground should agree with each other, which does not depend on the reference.
    shared = overlaps(parent, grids) if len(grids) > 1 else [[] for _ in grids]
    for n, (row, field) in enumerate(zip(rows, fields, strict=True)):
        names = [fields[o - 1]["name"] for o, _, _ in shared[n]]
        row["overlaps"] = [
            dict(field=a, correlation=c, samples=k) for a, (_, c, k) in zip(names, shared[n], strict=True)
        ]
        why = reasons(
            np.array([row["features"][f] for f in FEATURES]),
            row["score"],
            row["peak"],
            row["rival"],
            row["edge_nm"],
            float(parent.pitch.min()) / 10,
            [(o, c) for o, c, _ in shared[n] if rows[o - 1]["passed"]],  # only trusted neighbours count
        )
        row["reasons"] = why
        field["reasons"] = why
        field["overlaps"] = [dict(n=o, name=fields[o - 1]["name"], correlation=c) for o, c, _ in shared[n]]
    if out is not None:
        (out / "transforms.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    return dict(version=1, title=title, reference=reference, fields=fields)


def run(args):
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    payload = review(args.parent, args.children, args.title, args.device, args.limit, out)
    template = Path(__file__).with_name("viewer.html").read_text()
    encoded = json.dumps(payload, allow_nan=False).replace("<", r"\u003c")
    (out / "index.html").write_text(template.replace("__VOLUME_DATA__", encoded), encoding="utf-8")


def demo(args):
    from gloptem.volume.phantom import generate

    data = args.out / "synthetic"
    generate(data)
    args.parent = data / "medium.mrc"
    args.children = sorted(data.glob("field-*.mrc"))
    run(args)


def commands(parser):
    from gloptem.volume import agree, export

    p = parser.add_parser(
        "compare-3d", help="compare two registration reports of the same fields (WARP and IsoNet)"
    )
    p.add_argument("first", type=Path)
    p.add_argument("second", type=Path)
    p.add_argument("--out", type=Path, required=True, help="where to write agreement.json")
    p.set_defaults(run=agree.run)
    p = parser.add_parser(
        "export-3d", help="write each field resampled into the reference frame as MRC files"
    )
    p.add_argument("report", type=Path, help="transforms.json from register-3d")
    p.add_argument("--out", type=Path, required=True)
    p.set_defaults(run=export.run)
    for name in ("register-3d", "demo-3d"):
        demo_mode = name == "demo-3d"
        p = parser.add_parser(name, help="run the synthetic 3D demo" if demo_mode else "register MRC volumes")
        if not demo_mode:
            p.add_argument("parent", type=Path)
            p.add_argument("children", type=Path, nargs="+")
        p.add_argument("--device", choices=["cpu", "auto", "cuda"], default="auto")
        p.add_argument("--limit", type=int, default=256, help="maximum working samples per axis")
        p.add_argument("--out", type=Path, required=True)
        p.add_argument("--title", default="Synthetic specimen" if demo_mode else "Volume registration")
        p.set_defaults(run=demo if demo_mode else run)
