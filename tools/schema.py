"""Validate the distribution schema plus runtime invariants."""

import sys
import json
from pathlib import Path
import jsonschema
from suu.catalog import validate

schema = json.loads(
    (Path(__file__).resolve().parents[1] / "inputs/schema.json").read_text()
)
for path in sys.argv[1:]:
    doc = json.loads(Path(path).read_text())
    jsonschema.Draft202012Validator(schema).validate(doc)
    validate(doc)
    print("valid", len(doc["samples"]), "samples")
