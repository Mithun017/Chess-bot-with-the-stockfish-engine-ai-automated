import json
import os
import sys
from pathlib import Path

ROOT = Path(sys.executable).parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parents[1]
DATA = Path(os.getenv("CHESSMIND_DATA", ROOT / "data"))
DATA.mkdir(parents=True, exist_ok=True)
PREFS = DATA / "preferences.json"


def settings():
    defaults = json.loads((ROOT / "config.json").read_text(encoding="utf-8-sig"))
    if PREFS.exists():
        defaults.update(json.loads(PREFS.read_text(encoding="utf-8-sig")))
    return defaults


def save(cfg):
    tmp = PREFS.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    tmp.replace(PREFS)


def binary(cfg):
    if cfg["engine"]:
        return ROOT / cfg["engine"]
    path = next((ROOT / "engines" / "stockfish").glob("stockfish*.exe"), None)
    if not path:
        raise FileNotFoundError("Stockfish missing. Run scripts/setup.ps1.")
    return path
