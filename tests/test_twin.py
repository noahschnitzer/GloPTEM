import base64
import json
from argparse import Namespace

import numpy as np

from gloptem.volume import twin


def test_demo_contains_fitted_volumes_and_projected_signals(tmp_path):
    twin.demo(Namespace(out=tmp_path))
    html = (tmp_path / "index.html").read_text(encoding="utf-8")
    raw = html.split('id="twin-data">', 1)[1].split("</script>", 1)[0]
    payload = json.loads(raw)
    assert payload["reference"]["shape"] == [64, 128, 144]
    assert len(payload["fields"]) == 15
    assert [f["name"] for f in payload["fields"] if not f["passed"]] == ["field-control.mrc"]
    assert all(np.shape(f["methods"]["rigid"]) == (4, 4) for f in payload["fields"])
    for key in ("strength", "orientation"):
        grid = np.frombuffer(base64.b64decode(payload["simulation"][key]), np.uint8)
        assert grid.size == 128 * 144
        assert np.ptp(grid) > 0
    assert str(tmp_path) not in html


def test_twin_payload_does_not_break_out_of_its_data_element(tmp_path, monkeypatch):
    monkeypatch.setattr(twin, "demo_payload", lambda: {"title": "</script><script>alert(1)</script>"})
    twin.demo(Namespace(out=tmp_path))
    assert "</script><script>alert" not in (tmp_path / "index.html").read_text(encoding="utf-8")
