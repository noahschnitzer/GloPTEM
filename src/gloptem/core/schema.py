"""Print the JSON Schema that the TypeScript types are generated from."""

import json
from typing import Any

from gloptem.core.models import StoredRecord


def _tidy(node: Any, is_definition: bool = False) -> Any:
    """Adapt to what json-schema-to-typescript understands, so the types come out readable."""
    if isinstance(node, list):
        return [_tidy(n) for n in node]
    if not isinstance(node, dict):
        return node
    out: dict[str, Any] = {}
    for key, value in node.items():
        if key == "title" and not is_definition:
            continue  # otherwise every field becomes its own named type
        if key == "prefixItems":
            out["items"] = _tidy(value)  # the older spelling for tuples
        elif key in ("$defs", "properties"):
            out[key] = {name: _tidy(v, is_definition=key == "$defs") for name, v in value.items()}
        else:
            out[key] = _tidy(value)
    return out


def schema() -> str:
    # Serialization mode describes what the server sends, where fields with defaults are always present.
    raw = StoredRecord.model_json_schema(mode="serialization")
    return json.dumps(_tidy(raw, is_definition=True), indent=2) + "\n"


if __name__ == "__main__":
    print(schema(), end="")
