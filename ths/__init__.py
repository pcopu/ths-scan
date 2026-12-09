"""ths — PC-side tools for Toyota hybrid diagnostics logs recorded with `ths-scan`.

Everything about a particular car lives in its garage folder, `garage/<VIN>/` (untracked):
journal.md (the single journal file for that VIN), raw/ logs, decoded/ CSVs, ths.db, reports/.
Everything about a car *model* lives in a data pack, `packs/<name>.json` (tracked).
"""
__version__ = "0.3.0"
