"""Makes the export file and an empty sessions folder that e2e/tabs.spec.ts opens in the browser."""

import shutil
from pathlib import Path

from gloptem.core import bundle
from gloptem.core.models import GloptemRecord

ROOT = Path("/tmp/gloptem-e2e")
EXAMPLE = Path(__file__).resolve().parents[3] / "examples" / "u2"

shutil.rmtree(ROOT, ignore_errors=True)
(ROOT / "sessions").mkdir(parents=True)
text = (EXAMPLE / "records.jsonl").read_text(encoding="utf-8")
records = [GloptemRecord.model_validate_json(line).root for line in text.splitlines() if line.strip()]
bundle.write(records, ROOT / "u2.gloptem.zip", EXAMPLE)
