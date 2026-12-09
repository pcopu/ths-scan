"""Load ths-scan logs into the vehicle's SQLite database (garage/<VIN>/ths.db).

Tables
    logs     (log, kind, first_ms, last_ms, n_frames)
    frames   (ts_ms, log, ecu, req, rsp)          every positive reply, raw hex
    signals  (ts_ms, log, ecu, signal, value, unit)
             values decoded by the data pack and, for services listed in the pack's raw_dump,
             every byte ('21C3.b05') and big-endian word ('21C3.w05') so unknown data can be graphed
    events   (ts_ms, log, kind, text)             errors, resyncs, discoveries, DTCs, voice notes
Re-ingesting a log replaces its rows. Raw logs are never modified.
"""
import sqlite3
from pathlib import Path

from ths import journal
from ths.logfmt import EVENT, LINE, dtcs, ecu_id, file_time_ms
from ths.packs import Decoder, load_pack, pack_for_vin
from ths.workspace import db_path, raw_logs

SCHEMA = """
CREATE TABLE IF NOT EXISTS logs (log TEXT PRIMARY KEY, kind TEXT, first_ms INTEGER, last_ms INTEGER, n_frames INTEGER);
CREATE TABLE IF NOT EXISTS frames (ts_ms INTEGER, log TEXT, ecu TEXT, req TEXT, rsp TEXT);
CREATE TABLE IF NOT EXISTS signals (ts_ms INTEGER, log TEXT, ecu TEXT, signal TEXT, value REAL, unit TEXT);
CREATE TABLE IF NOT EXISTS events (ts_ms INTEGER, log TEXT, kind TEXT, text TEXT);
CREATE INDEX IF NOT EXISTS i_sig ON signals(signal, ts_ms);
CREATE INDEX IF NOT EXISTS i_sig_log ON signals(log, signal);
CREATE INDEX IF NOT EXISTS i_frames ON frames(log, ecu, req);
"""


def connect(vin: str) -> sqlite3.Connection:
    p = db_path(vin)
    p.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(p)
    con.executescript(SCHEMA)
    return con


def decode_values(dec: Decoder, ecu: str, req: bytes, rsp: bytes):
    if req[0] == 0x01 and len(req) > 1 and req[1] % 0x20 == 0:
        return  # supported-PID bitmaps are not values
    yield from dec.decode(ecu, req, rsp)


def ingest_log(con, dec: Decoder, path: Path) -> dict:
    log = path.name
    for t in ("frames", "signals", "events"):
        con.execute(f"DELETE FROM {t} WHERE log=?", (log,))
    base = file_time_ms(path)
    frames, sigs, events, codes_seen = [], [], [], {}
    last_t = base
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        m = LINE.match(line)
        if m:
            t = int(m["t"]) if m["t"] else base
            last_t = t
            ecu = ecu_id(m)
            if m["kind"] != "RSP":
                events.append((t, log, m["kind"].lower(), f"{ecu} {m['req']}: {m['rest'][:80]}"))
                continue
            req, rsp = bytes.fromhex(m["req"]), bytes.fromhex(m["rest"])
            if rsp and rsp[0] == 0x7F:
                events.append((t, log, "negative", f"{ecu} {m['req']}: NRC {rsp[2]:02X}" if len(rsp) > 2 else ""))
                continue
            frames.append((t, log, ecu, m["req"], m["rest"]))
            if rsp and req[0] in (0x03, 0x07, 0x0A, 0x13) and rsp[0] == req[0] + 0x40:
                codes = dtcs(rsp)
                for c in codes:
                    codes_seen.setdefault(c, set()).add(ecu)
                events.append((t, log, "dtc", f"{ecu}: " + (", ".join(f"{c} {dec.dtc_text.get(c, '')}".strip() for c in codes) or "none")))
            for sig, val, unit in decode_values(dec, ecu, req, rsp):
                sigs.append((t, log, ecu, sig, val, unit))
            continue
        e = EVENT.match(line)
        if e:
            t = int(e["t"]) if e["t"] else last_t
            events.append((t, log, e["kind"].lower().replace("## ", ""), e["text"][:200]))
    con.executemany("INSERT INTO frames VALUES (?,?,?,?,?)", frames)
    con.executemany("INSERT INTO signals VALUES (?,?,?,?,?,?)", sigs)
    con.executemany("INSERT INTO events VALUES (?,?,?,?)", events)
    kind = "drive" if log.startswith("drive-") else "scan"
    ts = [f[0] for f in frames] or [base]
    con.execute("INSERT OR REPLACE INTO logs VALUES (?,?,?,?,?)", (log, kind, min(ts), max(ts), len(frames)))
    return {"log": log, "frames": len(frames), "signals": len(sigs), "events": len(events), "first_ms": min(ts),
            "last_ms": max(ts), "dtcs": {c: sorted(e) for c, e in codes_seen.items()}}


def run(vin: str, logs: list[Path] | None = None, pack: str | None = None, note: bool = True) -> list[dict]:
    pk = load_pack(pack or pack_for_vin(vin))
    dec = Decoder(pk)
    print(f"vehicle {vin}  pack {pk.get('pack')} ({len(pk['signals'])} signal rules)")
    con = connect(vin)
    out = []
    for p in logs or raw_logs(vin):
        r = ingest_log(con, dec, Path(p))
        out.append(r)
        print(f"{r['log']}: {r['frames']} frames, {r['signals']} signal values, {r['events']} events")
        if note and r["frames"]:
            mins = (r["last_ms"] - r["first_ms"]) / 60000
            span = f" over {mins:.1f} min" if mins >= 0.1 else ""
            codes = ", ".join(f"{c} ({'/'.join(e)})" for c, e in sorted(r["dtcs"].items())) or "none"
            journal.add(vin, f"ingested `{r['log']}`: {r['frames']} replies{span}; DTCs seen: {codes}",
                        source="ingest", once_key=f"ingested `{r['log']}`")
    con.commit()
    con.close()
    print(f"-> {db_path(vin)}")
    return out
