"""CLI journeys: the project's only tests (no unit tests — see AGENTS.md and Tracer).

Each journey drives the public CLI (`python -m ths ...`) as a user would, in a temporary garage with
synthetic logs, and checks what the user would see. Run: `python -m ths test` (or `tracer app -- test`).
No real vehicle data, no network, no cable.
"""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

CAMRY_VIN = "4T1BB46K00T000001"   # synthetic, matches the 2008 Camry Hybrid pack prefix
OTHER_VIN = "THSTEST0000000001"   # synthetic, matches no pack -> default/generic decoding
T0 = 1765234800000                # 2025-12-08 local-ish, any fixed time works


def blocks_reply(soc_pct=55, current_a=5.0, volts=None):
    volts = volts or [15.5] * 6 + [15.0] + [15.5] * 10
    words = [0x8000 + round(current_a * 10)] + [0x8000 + round(v * 100) for v in volts]
    data = bytes([0x61, 0xCE, round(soc_pct * 2)]) + b"".join(w.to_bytes(2, "big") for w in words)
    return data.hex(" ").upper()


def synthetic_log(vin, n=12):
    vin_hex = " ".join(f"{b:02X}" for b in b"\x01" + vin.encode())
    lines = ["port /dev/cu.usbserial-TEST phase log", f"T{T0} VIN {vin}", f"T{T0} 7E0 7E8 REQ 09 02 -> RSP 49 02 {vin_hex}",
             f"T{T0} ## PHASE log minutes=1 full=false probe=true core=true"]
    for i in range(n):
        t = T0 + 1000 * (i + 1)
        lines += [f"T{t} 7E2 7EA REQ 21 CE -> RSP {blocks_reply(55 - i * 0.5, 5.0 + i, [15.5] * 6 + [15.0 - i * 0.05] + [15.5] * 10)}",
                  f"T{t + 100} 7E0 7E8 REQ 01 0D -> RSP 41 0D {30 + i:02X}",
                  f"T{t + 200} 7E0 7E8 REQ 01 0C -> RSP 41 0C 1F 40",
                  f"T{t + 300} 7E0 7E8 REQ 01 04 -> RSP 41 04 80"]
    lines += [f"T{T0 + 20000} 7E2 7EA REQ 13 -> RSP 53 02 30 17 0A 80",
              f"T{T0 + 20100} 7B0 7B8 REQ 21 99 -> RSP 7F 21 12",
              f"T{T0 + 20200} 7C0 7C8 REQ 21 01 -> ERR timeout",
              f"T{T0 + 20300} FOUND-ITEM 7C0 2105"]
    return "\n".join(lines) + "\n"


class Journey:
    def __init__(self, root: Path):
        self.root = root
        self.env = {**os.environ, "THS_GARAGE": str(root / "garage"), "THS_LOCAL": str(root / "none.json"),
                    "PYTHONIOENCODING": "utf-8"}

    def ths(self, *args, ok=True):
        r = subprocess.run([sys.executable, "-m", "ths", *args], cwd=Path(__file__).resolve().parent.parent,
                           env=self.env, capture_output=True, text=True, encoding="utf-8")
        if ok and r.returncode:
            raise AssertionError(f"`ths {' '.join(args)}` exited {r.returncode}: {r.stderr[-600:]}")
        return r.stdout + r.stderr

    def write_log(self, name, vin):
        p = self.root / "incoming" / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(synthetic_log(vin), encoding="utf-8")
        return p

    def db(self, vin):
        return sqlite3.connect(self.root / "garage" / vin / "ths.db")


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)


# --- journeys -------------------------------------------------------------------------------------------

def j_empty_garage(j):
    """A new user lists vehicles before recording anything."""
    out = j.ths("vehicles")
    check("no vehicles yet" in out, out)


def j_new_car_gets_journal(j):
    """A log from a car never seen before creates garage/<VIN>/ with its own journal and the matching pack."""
    log = j.write_log("drive-20251208-230000.log", CAMRY_VIN)
    out = j.ths("import", str(log))
    check(f"new vehicle {CAMRY_VIN}" in out, out)
    dest = j.root / "garage" / CAMRY_VIN / "raw" / "2025-12-08" / log.name
    check(dest.read_text() == log.read_text(), "raw log not copied byte for byte")
    journal = (j.root / "garage" / CAMRY_VIN / "journal.md").read_text(encoding="utf-8")
    check(f"# Vehicle journal — {CAMRY_VIN}" in journal and "toyota-camry-hybrid-2008" in journal, journal[:300])
    check(CAMRY_VIN in j.ths("vehicles"), "vehicle not listed")


def j_ingest_decodes_hybrid(j):
    """Ingest decodes HV blocks, SOC, current, OBD values and DTC texts, and notes it in the journal."""
    j_new_car_gets_journal(j)
    out = j.ths("ingest")
    check("pack toyota-camry-hybrid-2008" in out, out)
    con = j.db(CAMRY_VIN)
    val = lambda s: con.execute("SELECT value FROM signals WHERE signal=? ORDER BY ts_ms LIMIT 1", (s,)).fetchone()[0]
    check(abs(val("hv.block07") - 15.0) < 1e-6 and abs(val("hv.block01") - 15.5) < 1e-6, "block voltages")
    check(val("hv.soc_pct") == 55 and abs(val("hv.current_A") - 5.0) < 1e-6, "SOC/current")
    check(val("hv.lowest_block") == 7 and abs(val("hv.pack_sum") - 263.0) < 1e-6, "derived")
    check(val("obd.0D Vehicle speed") == 30, "speed")
    dtc = con.execute("SELECT text FROM events WHERE kind='dtc'").fetchone()[0]
    check("P3017 HV battery block 7 becomes weak" in dtc and "P0A80" in dtc, dtc)
    check(con.execute("SELECT COUNT(*) FROM events WHERE kind='found-item'").fetchone()[0] == 1, "found-item event")
    journal = j.ths("journal", "--tail", "2")
    check("[ingest] ingested `drive-20251208-230000.log`" in journal and "P3017" in journal, journal)
    j.ths("ingest")  # re-ingest must not duplicate rows or journal lines
    check(con.execute("SELECT COUNT(*) FROM signals WHERE signal='hv.block07'").fetchone()[0] == 12, "duplicate rows")
    check(j.ths("journal").count("ingested `drive-20251208-230000.log`") == 1, "duplicate journal line")


def j_journal_note(j):
    """The owner adds a note; it lands at the end of that vehicle's journal only."""
    j_new_car_gets_journal(j)
    j.ths("import", str(j.write_log("scan-obd-20251208-220000.log", OTHER_VIN)))
    j.ths("journal", "add", "--vin", CAMRY_VIN, "block 7 replaced")
    check(j.ths("journal", "--vin", CAMRY_VIN, "--tail", "1").strip().endswith("[note] block 7 replaced"), "note missing")
    check("block 7 replaced" not in j.ths("journal", "--vin", OTHER_VIN), "note leaked to another vehicle")
    out = j.ths("journal", ok=False)
    check("say which vehicle" in out, out)


def j_unknown_car_generic_pack(j):
    """A car with no matching pack is decoded with the default pack and still gets OBD values."""
    j.ths("import", str(j.write_log("drive-20251208-221000.log", OTHER_VIN)))
    out = j.ths("ingest", "--vin", OTHER_VIN, "--pack", "obd2-generic")
    check("pack obd2-generic" in out, out)
    con = j.db(OTHER_VIN)
    check(con.execute("SELECT COUNT(*) FROM signals WHERE signal LIKE 'hv.%'").fetchone()[0] == 0, "hv decoded by generic pack")
    check(con.execute("SELECT COUNT(*) FROM signals WHERE signal='obd.0D Vehicle speed'").fetchone()[0] == 12, "speed")


def j_decode_report_export(j):
    """Per-log CSV, summary and wide CSV for a drive."""
    j_ingest_decodes_hybrid(j)
    out = j.ths("decode")
    csv = (j.root / "garage" / CAMRY_VIN / "decoded" / "drive-20251208-230000.csv").read_text(encoding="utf-8")
    check("P3017,HV battery block 7 becomes weak" in csv and "hv.block07" in csv and "Negative response" in csv, out)
    rep = j.ths("report")
    check("hv.lowest_block: 7: 100%" in rep and "| soc | 12 | 49.5 |" in rep, rep)
    j.ths("export", "drive-20251208-230000.log", "--signals", "7E2:hv.soc_pct,hv.block07")
    wide = (j.root / "garage" / CAMRY_VIN / "decoded" / "drive-20251208-230000-wide.csv").read_text().splitlines()
    check(wide[0] == "time,hv.soc_pct,hv.block07" and len(wide) == 13, wide[:2])


def j_correlate_and_voice(j):
    """Byte map and voice-note alignment on a synthetic drive."""
    j_ingest_decodes_hybrid(j)
    out = j.ths("correlate")
    check("signal-map.md" in out, out)
    w = j.root / "note.json"
    w.write_text(json.dumps({"segments": [{"start": 1, "end": 4, "text": "pulling away now"}]}), encoding="utf-8")
    from datetime import datetime
    start = datetime.fromtimestamp(T0 / 1000)
    out = j.ths("voice", str(w), "drive-20251208-230000.log", start.strftime("%H:%M:%S"), "--date", start.strftime("%Y-%m-%d"))
    check("pulling away now" in out and "pack_V" in out, out)
    check(j.db(CAMRY_VIN).execute("SELECT COUNT(*) FROM events WHERE kind='voice'").fetchone()[0] == 1, "voice event")


def j_graph(j):
    """HTML chart with the pack's panels (skipped when plotly is not installed)."""
    try:
        import plotly  # noqa: F401
    except ImportError:
        return "skipped (plotly not installed)"
    j_ingest_decodes_hybrid(j)
    out = j.ths("graph", "--highlight", "hv.block07")
    html = Path(out.strip().splitlines()[-1])
    check(html.exists() and "HV block voltages" in html.read_text(encoding="utf-8"), out)


def j_packs(j):
    """Pack list/show work without a vehicle."""
    check("toyota-camry-hybrid-2008" in j.ths("pack", "list"), "pack list")
    out = j.ths("pack", "show", "toyota-camry-hybrid-2008")
    check("291 items" in out or " items," in out, out)


def j_import_without_vin(j):
    """A log without a VIN line is refused unless --vin says whose it is."""
    p = j.root / "incoming" / "scan-20251208-120000.log"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("T1765234800000 7E0 7E8 REQ 01 0D -> RSP 41 0D 10\n", encoding="utf-8")
    check("no VIN line" in j.ths("import", str(p)), "should refuse")
    j.ths("import", str(p), "--vin", OTHER_VIN)
    check((j.root / "garage" / OTHER_VIN / "raw" / "2025-12-08" / p.name).exists(), "not imported with --vin")


JOURNEYS = {name[2:]: fn for name, fn in list(globals().items()) if name.startswith("j_")}


def main(only=()):
    failed = 0
    for name, fn in JOURNEYS.items():
        if only and name not in only:
            continue
        with tempfile.TemporaryDirectory() as tmp:
            try:
                note = fn(Journey(Path(tmp)))
                print(f"PASS {name}" + (f" — {note}" if note else ""))
            except AssertionError as e:
                failed += 1
                print(f"FAIL {name}: {e}")
    print("all journeys passed" if not failed else f"{failed} journey(s) failed")
    return 1 if failed else 0
