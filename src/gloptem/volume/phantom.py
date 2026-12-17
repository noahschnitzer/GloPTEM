"""Reproducible textured 3D phantoms. No reconstruction or microscope simulator is implied."""

import json
from pathlib import Path

import numpy as np
from scipy import fft
from scipy import ndimage as ndi
from scipy.spatial.transform import Rotation

PITCH = np.array([6.0, 4.0, 4.0])  # z, y, x angstroms
SHAPE = (64, 128, 144)
FIELD = (44, 64, 72)


def specimen(rng, shape=SHAPE):
    """A mixture of granular density, membrane-like shells and smooth local texture."""
    density = rng.standard_normal(shape, dtype=np.float32)
    density = ndi.gaussian_filter(density, (0.7, 1, 1)) * 4
    for _ in range(70):
        centre = rng.integers(0, shape)
        radius = rng.uniform(3, 16)
        box = tuple(slice(max(0, c - 20), min(s, c + 21)) for c, s in zip(centre, shape, strict=True))
        axes = np.ogrid[box]
        distance = np.sqrt(
            sum(((axis - c) * p / 4) ** 2 for axis, c, p in zip(axes, centre, PITCH, strict=True))
        )
        density[box] += rng.uniform(1, 3) * np.exp(-(((distance - radius) / 1.1) ** 2))
    return density


def acquire(density, rng, noise, tilt):
    """Approximate a single tilt axis using a Fourier wedge followed by independent noise."""
    z, y, x = density.shape
    kz = np.abs(fft.fftfreq(z))[:, None, None] / PITCH[0]
    kx = fft.rfftfreq(x)[None, None, :] / PITCH[2]
    missing = kz > kx * np.tan(np.deg2rad(tilt))
    signal = np.asarray(fft.irfftn(fft.rfftn(density) * ~missing, s=(z, y, x)), dtype=np.float32)
    signal -= signal.mean()
    signal /= max(signal.std(), 1e-6)
    return signal + noise * rng.standard_normal(signal.shape, dtype=np.float32)


def sample(scene, rng, angle=7.0, noise=0.5, tilt=58.0, unrelated=False, inplane=None, centre=None):
    """A field cut from the scene. `inplane` turns it about the depth axis, `centre` says where it sits."""
    where = rng.uniform([17, 25, 26], np.array(scene.shape) - [18, 26, 27])
    angles = rng.uniform(-angle, angle, 3)
    if inplane is not None:
        angles[0] = inplane
    centre = where if centre is None else np.asarray(centre, float)
    rot = Rotation.from_euler("xyz", angles, degrees=True).as_matrix()
    matrix = np.eye(4)
    matrix[:3, :3] = np.diag(1 / PITCH) @ rot @ np.diag(PITCH / 2)
    matrix[:3, 3] = centre - matrix[:3, :3] @ ((np.array(FIELD) - 1) / 2)
    source = specimen(rng) if unrelated else scene
    crop = ndi.affine_transform(source, matrix, output_shape=FIELD, order=1)
    return acquire(crop, rng, noise, tilt), None if unrelated else matrix


CASES = ["rotated 25°", "rotated 40°", "cut off at the edge", "reference thinner than the field"]


def failure(label, scene, rng):
    """The reference array, and the field's data and true pose, for one named failure."""
    middle = np.array(scene.shape) / 2
    if label.startswith("rotated"):
        data, truth = sample(scene, rng, 3, 0.55, 60, inplane=float(label.split()[1].rstrip("°")))
        return acquire(scene, rng, 0.45, 65), data, truth
    if label == "cut off at the edge":
        # The field is 22 reference planes deep and centred 5 planes in, so about half hangs outside.
        centre = [5.0, middle[1], middle[2]]
        data, truth = sample(scene, rng, 4, 0.55, 60, centre=centre)
        return acquire(scene, rng, 0.45, 65), data, truth
    centre = [middle[0], middle[1], middle[2]]
    data, truth = sample(scene, rng, 4, 0.55, 60, centre=centre)
    thin = acquire(scene[int(middle[0]) - 8 : int(middle[0]) + 8], rng, 0.45, 65)
    assert truth is not None
    truth = truth.copy()
    truth[0, 3] -= int(middle[0]) - 8  # the slab starts there
    return thin, data, truth


def generate(out: Path, seed: int = 1601, count: int = 14):
    import mrcfile

    def write(name, values, pitch):
        with mrcfile.new(str(out / name)) as m:
            m.set_data(values.astype(np.float32))
            m.voxel_size = tuple(pitch[::-1])

    out.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    scene = specimen(rng)
    write("medium.mrc", acquire(scene, rng, 0.35, 65), PITCH)
    truth = {}
    for i in range(count + 1):
        noise = [0.25, 0.55, 0.9][i % 3]
        tilt = [50, 60, 70][(i // 3) % 3]
        child, matrix = sample(scene, rng, noise=noise, tilt=tilt, unrelated=i == count)
        name = f"field-{i + 1:02}.mrc" if matrix is not None else "field-control.mrc"
        write(name, child, PITCH / 2)
        truth[name] = {
            "matrix": matrix.tolist() if matrix is not None else None,
            "noise": noise,
            "tilt": tilt,
        }
    (out / "truth.json").write_text(json.dumps(truth, indent=2))
