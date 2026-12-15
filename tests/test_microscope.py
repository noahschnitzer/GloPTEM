from types import SimpleNamespace as NS

from gloptem.microscope.autoscript import read_state


class Optics:
    optical_mode = "Stem"
    projector_mode = "Diffraction"
    scan_field_of_view = 1e-7
    scan_rotation = 0.1
    spot_size_index = 6
    blanker = NS(is_beam_blanked=False)
    deflectors = NS(beam_shift=NS(x=1e-9, y=-2e-9))
    focusing = NS(stem=NS(objective=NS(defocus=-5e-9)))

    @property
    def convergence_angle(self):
        raise RuntimeError("not available in this mode")


def test_one_unavailable_value_does_not_hide_the_rest():
    stage = NS(position=NS(x=1e-6, y=2e-6, z=0.0, a=0.05, b=None), is_moving=False)
    microscope = NS(
        specimen=NS(stage=stage), optics=Optics(), source=NS(acceleration_voltage=NS(value=300e3))
    )
    state = read_state(microscope)
    assert state.stage.alpha == 0.05 and state.stage.beta is None
    assert state.optics.beam_shift == (1e-9, -2e-9)
    assert state.optics.convergence_angle is None
    assert state.unavailable == {"convergence_angle": "RuntimeError: not available in this mode"}


def test_nothing_readable_still_gives_a_record():
    assert len(read_state(NS()).unavailable) == 12
