"""Per-log CSV: one row per decoded value, for reading a scan in a spreadsheet.

Columns: timestamp, source_log, ecu, ecu_name, kind, key, name, value, unit, raw
kind: signal (decoded by the data pack) | dtc | info (VIN, calibration ids) | negative | error | raw
"""
import csv
import re
from datetime import datetime
from pathlib import Path

from ths.logfmt import LINE, dtcs, ecu_id
from ths.packs import Decoder, load_pack, pack_for_vin
from ths.workspace import raw_logs, vdir

RAW_DUMP = re.compile(r"^[0-9A-F]{4,}\.[bw]\d\d$")  # per-byte dumps stay in the database only
HEADER = ["timestamp", "source_log", "ecu", "ecu_name", "kind", "key", "name", "value", "unit", "raw"]


def _ascii(bs):
    return "".join(chr(c) for c in bs if 32 <= c < 127)


def decode_line(dec: Decoder, m):
    ecu, reqhex = ecu_id(m), m["req"]
    if m["kind"] != "RSP":
        return [("error", reqhex, m["kind"].lower(), m["rest"][:120], "", "")]
    req, rsp, raw = bytes.fromhex(reqhex), bytes.fromhex(m["rest"]), m["rest"]
    if not rsp:
        return []
    if rsp[0] == 0x7F:
        return [("negative", reqhex, "Negative response", f"NRC 0x{rsp[2]:02X}" if len(rsp) > 2 else "?", "", raw)]
    sid = req[0]
    if sid in (0x03, 0x07, 0x0A, 0x13) and rsp[0] == sid + 0x40:
        codes = dtcs(rsp)
        return [("dtc", reqhex, "DTC", c, dec.dtc_text.get(c, ""), raw) for c in codes] or [("dtc", reqhex, "DTCs", "none", "", raw)]
    if sid == 0x09 and len(req) > 1 and req[1] in (0x02, 0x04):
        body = rsp[3:]
        if req[1] == 0x02:
            return [("info", reqhex, "VIN", _ascii(body), "", raw)]
        return [("info", reqhex, f"Calibration ID {i // 16 + 1}", _ascii(body[i:i + 16]), "", raw) for i in range(0, len(body), 16)]
    if sid == 0x01 and len(req) > 1 and req[1] % 0x20 == 0:
        return [("pid-bitmap", reqhex, "Supported PIDs bitmap", rsp[2:].hex().upper(), "", raw)]
    rows = [("signal", reqhex, n, v, u, raw) for n, v, u in dec.decode(ecu, req, rsp) if not RAW_DUMP.match(n)]
    return rows or [("raw", reqhex, f"Service 0x{sid:02X} response", rsp.hex(" ").upper(), "", raw)]


def decode_file(dec: Decoder, path: Path, out_dir: Path):
    rows = []
    ts = ""
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        m = LINE.match(line.strip())
        if not m:
            continue
        if m["t"]:
            ts = datetime.fromtimestamp(int(m["t"]) / 1000).isoformat(timespec="milliseconds")
        ecu = ecu_id(m)
        for r in decode_line(dec, m):
            rows.append([ts, path.name, ecu, dec.ecu_names.get(ecu, ""), *r])
    out = out_dir / (path.stem + ".csv")
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(HEADER)
        w.writerows(rows)
    return out, rows


def run(vin: str, logs: list[Path] | None = None, pack: str | None = None):
    dec = Decoder(load_pack(pack or pack_for_vin(vin)))
    for p in logs or raw_logs(vin):
        out, rows = decode_file(dec, Path(p), vdir(vin) / "decoded")
        print(f"{Path(p).name}: {len(rows)} values -> {out}")
        seen = set()
        for r in rows:
            if r[4] == "dtc" and (r[2], r[7]) not in seen:
                seen.add((r[2], r[7]))
                print(f"   {r[2]} DTC: {r[7]} {r[8]}")
