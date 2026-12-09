"""Bring logs into the garage: `ths import` (local files) and `ths pull` (from the scan computer).

A log goes to garage/<VIN>/raw/<YYYY-MM-DD>/ using the VIN line ths-scan prints (or --vin), and the date in
its file name. Files are copied, never modified. The scan computer keeps the same layout under
~/camry/garage/ (its own journal.md per VIN, plus _incoming/ for logs written before the VIN was known).
"""
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from ths import journal
from ths.packs import pack_for_vin
from ths.workspace import local_config, log_vin, vdir, VIN_RE


def import_logs(paths: list[Path], vin: str | None = None) -> list[Path]:
    out = []
    for p in map(Path, paths):
        v = vin or log_vin(p)
        if not v:
            print(f"SKIP {p.name}: no VIN line in the log; pass --vin")
            continue
        m = re.search(r"(\d{4})(\d{2})(\d{2})-\d{6}", p.name)
        day = f"{m[1]}-{m[2]}-{m[3]}" if m else "undated"
        dest = vdir(v) / "raw" / day / p.name
        if journal.ensure(v, pack_for_vin(v)):
            print(f"new vehicle {v}: journal {journal.journal_path(v)}")
        if dest.exists() and dest.stat().st_size >= p.stat().st_size:
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, dest)
        print(f"{p.name} -> {dest}")
        out.append(dest)
    return out


def pull(host: str | None = None, remote: str = "camry/garage") -> list[Path]:
    """Copy the scan computer's garage (logs + journal lines) into this one, over scp."""
    host = host or os.environ.get("THS_SCAN_HOST") or local_config().get("scan_host")
    if not host:
        raise SystemExit("no scan computer: pass --host user@host or set scan_host in ths.local.json")
    with tempfile.TemporaryDirectory() as tmp:
        r = subprocess.run(["scp", "-r", "-q", "-o", "BatchMode=yes", f"{host}:{remote}", tmp])
        if r.returncode:
            raise SystemExit(f"scp from {host}:{remote} failed ({r.returncode})")
        root = Path(tmp) / Path(remote).name
        new = []
        for d in sorted(root.iterdir()) if root.exists() else []:
            logs = sorted(d.rglob("*.log"))
            if VIN_RE.match(d.name):
                new += import_logs(logs, d.name)
                j = d / "journal.md"
                if j.exists():
                    n = journal.merge_lines(d.name, j.read_text(encoding="utf-8").splitlines())
                    if n:
                        print(f"{d.name}: {n} journal lines from the scan computer")
            else:  # _incoming
                new += import_logs(logs)
        return new
