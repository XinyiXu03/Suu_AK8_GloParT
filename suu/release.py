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


def compatible_data_payload(run, release):
    """Only the reviewed predecessor may use the new data publication gates."""
    import zipfile

    if release != "082ced98006728aea8800a001bb4585d4bf689d95a1ba8583b680099b77223cf":
        return False
    root = Path(__file__).parent
    current = set(json.loads((root / "pins.json").read_text())) | {"pins.json"}
    previous = current - {"upstream.py"}
    changed = {
        "pins.json",
        "__main__.py",
        "release.py",
        "jobs.py",
        "overlap.py",
        "finalize.py",
    }
    h = hashlib.sha256()
    with zipfile.ZipFile(run / "payload.zip") as z:
        if sorted(z.namelist()) != sorted("suu/" + name for name in previous):
            return False
        for name in sorted(previous):
            data = z.read("suu/" + name)
            if name not in changed and data != (root / name).read_bytes():
                return False
            h.update(name.encode() + b"\0" + data)
    return h.hexdigest() == release
