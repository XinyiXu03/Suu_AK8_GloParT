"""Create a release lock after review. Never called automatically by the runner."""

import hashlib
import json
from pathlib import Path

root = Path(__file__).resolve().parents[1] / "suu"
locked = {
    p.name: hashlib.sha256(p.read_bytes()).hexdigest()
    for p in sorted(root.iterdir())
    if p.suffix in (".py", ".json", ".sh") and p.name != "pins.json"
}
(root / "pins.json").write_text(json.dumps(locked, indent=2, sort_keys=True) + "\n")
