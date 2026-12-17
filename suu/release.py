import hashlib
import json
from pathlib import Path


def fingerprint():
    root = Path(__file__).parent
    pins = json.loads((root / "pins.json").read_text())
    actual = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in root.iterdir()
        if p.suffix in (".py", ".json", ".sh") and p.name != "pins.json"
    }
    if actual != pins:
        raise ValueError("review and pin this release before preparing jobs")
    h = hashlib.sha256()
    for p in sorted(Path(__file__).parent.iterdir()):
        if p.suffix in (".py", ".json", ".sh"):
            h.update(p.name.encode() + b"\0" + p.read_bytes())
    return h.hexdigest()


def legacy_fingerprint():
    h = hashlib.sha256()
    for n in (
        "selection.py",
        "core.py",
        "legacy.py",
        "triggers.py",
        "certification.py",
        "weights.py",
        "golden.json",
    ):
        h.update((Path(__file__).parent / n).read_bytes())
    return h.hexdigest()
