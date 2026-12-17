"""Compare two registration reports of the same fields, such as the WARP and IsoNet reconstructions.

The two reconstructions of an acquisition are made from the same tilt series, so where a field belongs
should not depend on which one is used. Their disagreement, in nm and degrees, is a check on accuracy that
needs no ground truth. It assumes both reconstructions share a physical origin, as reconstructions
from one tilt series do.
"""

import json
from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation


def disagreement(first: dict, second: dict, pitch_a, pitch_b, child_a, child_b, shape) -> dict:
    """RMS displacement (nm) over the field's volume and relative rotation (degrees) between two poses."""
    shape = np.asarray(shape, float)
    grid = np.array(
        np.meshgrid(*(np.linspace(0, n - 1, 9) for n in shape), indexing="ij"), dtype=float
    ).reshape(3, -1)
    physical = grid * np.asarray(child_a)[:, None]  # Å in the field, from the first report's voxels

    def reference(m, parent, child):
        m = np.asarray(m)
        return (m[:3, :3] @ (physical / np.asarray(child)[:, None]) + m[:3, 3, None]) * np.asarray(parent)[
            :, None
        ]

    delta = reference(first, pitch_a, child_a) - reference(second, pitch_b, child_b)

    def rotation(m, parent, child):
        return np.diag(parent) @ np.asarray(m)[:3, :3] @ np.diag(1 / np.asarray(child))

    relative = rotation(first, pitch_a, child_a) @ np.linalg.inv(rotation(second, pitch_b, child_b))
    return dict(
        rms_nm=float(np.sqrt(np.mean(np.sum(delta**2, axis=0))) / 10),
        centre_nm=float(np.linalg.norm(delta.mean(axis=1)) / 10),
        rotation_deg=float(np.degrees(Rotation.from_matrix(relative).magnitude())),
    )


def compare(first_report: Path, second_report: Path, method: str = "rigid") -> dict:
    """Pair fields by file name (or by order if the names differ) and measure how far apart the poses are."""
    a, b = (json.loads(p.read_text()) for p in (first_report, second_report))
    names_a = [Path(f["path"]).name for f in a["fields"]]
    names_b = [Path(f["path"]).name for f in b["fields"]]
    by_name = set(names_a) == set(names_b)
    if not by_name and len(names_a) != len(names_b):
        raise ValueError(
            "The reports have different fields and different numbers of them, so they cannot be paired"
        )
    rows = []
    for i, fa in enumerate(a["fields"]):
        fb = b["fields"][names_b.index(names_a[i])] if by_name else b["fields"][i]
        shape = fa.get("shape_voxels")
        if shape is None:
            raise ValueError("The report predates `shape_voxels`; register again to compare")
        result = disagreement(
            fa["methods"][method],
            fb["methods"][method],
            a["pitch_angstrom_zyx"],
            b["pitch_angstrom_zyx"],
            fa["pitch_angstrom_zyx"],
            fb["pitch_angstrom_zyx"],
            shape,
        )
        rows.append(dict(first=names_a[i], second=Path(fb["path"]).name, **result))
    rms = [r["rms_nm"] for r in rows]
    return dict(
        paired_by="name" if by_name else "order",
        median_rms_nm=float(np.median(rms)),
        worst_rms_nm=float(np.max(rms)),
        fields=rows,
    )


def run(args):
    result = compare(args.first, args.second)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    print(
        f"Paired by {result['paired_by']}. Disagreement: median {result['median_rms_nm']:.2f} nm, "
        f"worst {result['worst_rms_nm']:.2f} nm"
    )
    for r in result["fields"]:
        print(f"{r['first']:28} {r['rms_nm']:7.2f} nm  {r['rotation_deg']:6.2f}°")
