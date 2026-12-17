from functools import lru_cache
import hashlib
from pathlib import Path
from coffea.lumi_tools import LumiMask

GOLD = "32572466413b0b2ee72ebe18b1e556e7e083f550e74e596830be4f10aa25bf9d"


@lru_cache(maxsize=1)
def mask():
    path = Path(__file__).with_name("golden.json")
    if hashlib.sha256(path.read_bytes()).hexdigest() != GOLD:
        raise ValueError("certification hash mismatch")
    return LumiMask(str(path))
