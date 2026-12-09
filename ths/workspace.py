"""Where things live: the repo, the packs, and the per-vehicle garage.

The garage defaults to <repo>/garage/. Override it with THS_GARAGE or with "garage" in the untracked
ths.local.json at the repo root (e.g. when the repo's drive is full). One folder per VIN:

    garage/<VIN>/journal.md     the vehicle's journal (one file per VIN, never committed)
    garage/<VIN>/raw/<date>/    raw ths-scan logs (never edited)
    garage/<VIN>/decoded/       CSVs from `ths decode`
    garage/<VIN>/ths.db         SQLite from `ths ingest`
    garage/<VIN>/reports/       charts and generated reports
    garage/<VIN>/timeline.csv   hand-kept event timeline (optional)
"""
import json
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VIN_RE = re.compile(r"^[A-HJ-NPR-Z0-9]{17}$")


def local_config() -> dict:
    p = Path(os.environ.get("THS_LOCAL", ROOT / "ths.local.json"))
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def garage() -> Path:
    g = os.environ.get("THS_GARAGE") or local_config().get("garage")
    return Path(g) if g else ROOT / "garage"


def vins() -> list[str]:
    g = garage()
    return sorted(p.name for p in g.iterdir() if p.is_dir() and VIN_RE.match(p.name)) if g.exists() else []


def resolve_vin(vin: str | None) -> str:
    """The VIN given (a unique prefix or suffix is enough), or the only vehicle in the garage."""
    have = vins()
    if vin:
        v = vin.upper()
        hits = [x for x in have if x.startswith(v) or x.endswith(v)]
        if len(hits) == 1:
            return hits[0]
        if VIN_RE.match(v):
            return v
        raise SystemExit(f"no single vehicle matches {vin!r} in {garage()} (have: {', '.join(have) or 'none'})")
    if len(have) == 1:
        return have[0]
    raise SystemExit(f"say which vehicle with --vin (garage {garage()} has: {', '.join(have) or 'none'})")


def vdir(vin: str) -> Path:
    return garage() / vin


def db_path(vin: str) -> Path:
    return vdir(vin) / "ths.db"


def journal_path(vin: str) -> Path:
    return vdir(vin) / "journal.md"


def raw_logs(vin: str) -> list[Path]:
    r = vdir(vin) / "raw"
    return sorted((p for p in r.rglob("*.log") if "INVALID" not in p.name), key=lambda p: p.name) if r.exists() else []


def log_vin(path: Path) -> str | None:
    """VIN printed by ths-scan near the top of a log ('VIN <vin>' or 'PACK-NEW VIN <vin>')."""
    with open(path, encoding="utf-8", errors="replace") as f:
        for i, line in enumerate(f):
            m = re.search(r"\bVIN ([A-HJ-NPR-Z0-9]{17})\b", line)
            if m:
                return m.group(1)
            if i > 200:
                return None
    return None
