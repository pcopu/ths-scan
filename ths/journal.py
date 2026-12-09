"""The per-vehicle journal: garage/<VIN>/journal.md — one untracked Markdown file per VIN.

Sections: # Vehicle, # Findings, # Sessions. Notes are appended at the end (Sessions grows downward).
ths-scan (on the scan computer) and `ths ingest` add automatic one-line entries.
"""
from datetime import datetime

from ths.workspace import journal_path

TEMPLATE = """# Vehicle journal — {vin}

Untracked: one file per VIN. Append notes with `python -m ths journal add "..."`; `ths-scan` and
`ths ingest` add automatic lines. Say what is evidence and what is inference; cite the log.

# Vehicle

- VIN: {vin}
- Data pack: {pack}
- Model, mileage, history:

# Findings

| # | Finding | Status | Evidence |
|---|---|---|---|

# Sessions

"""


def ensure(vin: str, pack: str = "?") -> bool:
    """Create the journal if missing. Returns True if it was created."""
    p = journal_path(vin)
    if p.exists():
        return False
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(TEMPLATE.format(vin=vin, pack=pack), encoding="utf-8")
    return True


def add(vin: str, text: str, source: str = "note", when: datetime | None = None, once_key: str | None = None) -> bool:
    """Append one entry. With once_key, skip if that key is already in the journal. Returns True if written."""
    ensure(vin)
    p = journal_path(vin)
    body = p.read_text(encoding="utf-8")
    if once_key and once_key in body:
        return False
    stamp = (when or datetime.now()).strftime("%Y-%m-%d %H:%M")
    line = f"- {stamp} [{source}] {text}"
    if once_key and once_key not in line:
        line += f" <!-- {once_key} -->"
    with p.open("a", encoding="utf-8") as f:
        f.write(("" if body.endswith("\n") else "\n") + line + "\n")
    return True


def merge_lines(vin: str, lines: list[str]) -> int:
    """Append entries (from the scan computer's copy of the journal) that this journal lacks."""
    ensure(vin)
    p = journal_path(vin)
    have = set(p.read_text(encoding="utf-8").splitlines())
    new = [x for x in lines if x.startswith("- ") and x not in have]
    if new:
        with p.open("a", encoding="utf-8") as f:
            f.write("\n".join(new) + "\n")
    return len(new)
