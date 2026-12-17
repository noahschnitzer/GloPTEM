"""Write each registered field resampled into the reference's frame, with the reference over the same box.

The two MRC files per field share the reference's voxel size and an origin, so any viewer that honours the
MRC origin, such as ChimeraX, overlays them without further transforms. Voxels the field does not cover
are zero.
"""

import json
from pathlib import Path

import numpy as np
from scipy import ndimage as ndi


def resample(parent, child, m, parent_pitch, child_pitch) -> tuple[np.ndarray, np.ndarray]:
    """The child on the parent's voxel grid in the box that holds it. Returns (volume, first parent index)."""
    corners = np.array([[i, j, k] for i in (0, 1) for j in (0, 1) for k in (0, 1)]) * (
        np.array(child.shape) - 1
    )
    reach = corners @ m[:3, :3].T + m[:3, 3]
    low = np.maximum(np.floor(reach.min(axis=0)).astype(int), 0)
    high = np.minimum(np.ceil(reach.max(axis=0)).astype(int) + 1, parent.shape)
    inverse = np.linalg.inv(m)
    # Smooth the finer volume to the coarser grid's resolution first, so resampling does not alias.
    ratio = np.maximum(np.asarray(parent_pitch) / np.asarray(child_pitch), 1.0)
    source = ndi.gaussian_filter(np.asarray(child, dtype="f"), 0.45 * ratio)
    volume = ndi.affine_transform(
        source,
        inverse[:3, :3],
        offset=inverse[:3, 3] + inverse[:3, :3] @ low,
        output_shape=tuple(int(n) for n in high - low),
        order=1,
        cval=0.0,
    )
    return volume.astype("f"), low


def run(args):
    import mrcfile

    report = json.loads(args.report.read_text())
    args.out.mkdir(parents=True, exist_ok=True)
    pitch = np.array(report["pitch_angstrom_zyx"], float)
    with mrcfile.mmap(report["reference"], mode="r") as parent:
        assert parent.data is not None
        for row in report["fields"]:
            path = Path(row["path"])
            with mrcfile.mmap(str(path), mode="r") as child:
                volume, low = resample(
                    parent.data,
                    child.data,
                    np.asarray(row["methods"]["rigid"]),
                    pitch,
                    row["pitch_angstrom_zyx"],
                )
            box = tuple(slice(int(a), int(a) + n) for a, n in zip(low, volume.shape, strict=True))
            reference = np.asarray(parent.data[box], dtype="f")
            for name, data in (
                (path.stem + "_in_reference", volume),
                (path.stem + "_reference_crop", reference),
            ):
                with mrcfile.new(str(args.out / f"{name}.mrc"), overwrite=True) as m:
                    m.set_data(data)
                    m.voxel_size = tuple(pitch[::-1])
                    oz, oy, ox = (float(v) for v in np.asarray(low, float) * pitch)  # Å
                    header = m.header
                    assert header is not None
                    header.origin.x, header.origin.y, header.origin.z = ox, oy, oz
            print(
                f"{path.name}: {volume.shape[2]}×{volume.shape[1]}×{volume.shape[0]} reference voxels",
                flush=True,
            )
