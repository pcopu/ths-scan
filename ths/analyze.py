"""Analysis over the vehicle database: summary, wide export, byte correlation, voice-note alignment.

Reference signals (what unknown bytes are compared with, what the summary and voice table show) come from
the pack's "references" list: [{"name": "speed", "ecu": "7E0", "signal": "obd.0D Vehicle speed"}, ...].
"""
import bisect
import csv
import json
import math
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from ths.ingest import connect
from ths.packs import load_pack, pack_for_vin
from ths.workspace import vdir


def refs(vin, pack=None):
    return load_pack(pack or pack_for_vin(vin)).get("references", [])


def logs_of(con, logs, kind=None):
    if logs:
        return logs
    q = "SELECT log FROM logs" + (" WHERE kind=?" if kind else "") + " ORDER BY first_ms"
    return [r[0] for r in con.execute(q, (kind,) if kind else ())]


def summary(vin, logs=None, pack=None):
    """Per log: duration, DTCs, and min/mean/max of each reference signal; counts for 'argmin' signals."""
    con = connect(vin)
    pk = load_pack(pack or pack_for_vin(vin))
    argmins = [d["name"] for d in pk.get("derived", []) if d["fn"] == "argmin1"]
    for log in logs_of(con, logs):
        first, last, n = con.execute("SELECT first_ms, last_ms, n_frames FROM logs WHERE log=?", (log,)).fetchone()
        print(f"\n## {log}  ({datetime.fromtimestamp(first / 1000):%Y-%m-%d %H:%M} – {datetime.fromtimestamp(last / 1000):%H:%M}, {n} replies)")
        codes = Counter(t for (t,) in con.execute("SELECT text FROM events WHERE log=? AND kind='dtc'", (log,)))
        for t, k in codes.items():
            print(f"DTC read x{k}: {t}")
        print("| signal | n | min | mean | max |\n|---|---|---|---|---|")
        for r in pk.get("references", []):
            v = [x for (x,) in con.execute("SELECT value FROM signals WHERE log=? AND ecu=? AND signal=?", (log, r["ecu"], r["signal"]))]
            if v:
                print(f"| {r['name']} | {len(v)} | {min(v):g} | {sum(v) / len(v):.3g} | {max(v):g} |")
        for a in argmins:
            c = Counter(int(x) for (x,) in con.execute("SELECT value FROM signals WHERE log=? AND signal=?", (log, a)))
            if c:
                tot = sum(c.values())
                print(f"{a}: " + ", ".join(f"{k}: {v / tot:.0%}" for k, v in c.most_common(5)))


def export(vin, log, signals=None, pack=None) -> Path:
    """Wide CSV: one row per sample of the first signal, with the latest value of each other signal."""
    con = connect(vin)
    sigs = signals or [(r["ecu"], r["signal"]) for r in refs(vin, pack)]
    sigs = [s if isinstance(s, tuple) else (None, s) for s in sigs]
    pts = []
    for i, (ecu, s) in enumerate(sigs):
        q = "SELECT ts_ms, value FROM signals WHERE log=? AND signal=?" + (" AND ecu=?" if ecu else "")
        pts += [(t, i, v) for t, v in con.execute(q, (log, s, ecu) if ecu else (log, s))]
    pts.sort()
    out = vdir(vin) / "decoded" / (Path(log).stem + "-wide.csv")
    out.parent.mkdir(parents=True, exist_ok=True)
    latest = [""] * len(sigs)
    n = 0
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["time"] + [s for _, s in sigs])
        for t, i, v in pts:
            latest[i] = v
            if i == 0:
                w.writerow([datetime.fromtimestamp(t / 1000).isoformat(timespec="milliseconds")] + latest)
                n += 1
    print(f"{n} rows -> {out}")
    return out


def _pearson(a, b):
    n = len(a)
    if n < 8:
        return None
    ma, mb = sum(a) / n, sum(b) / n
    va, vb = sum((x - ma) ** 2 for x in a), sum((y - mb) ** 2 for y in b)
    return None if va == 0 or vb == 0 else sum((x - ma) * (y - mb) for x, y in zip(a, b)) / math.sqrt(va * vb)


def correlate(vin, logs=None, pack=None) -> Path:
    """For every raw byte (and its word), the reference signal it tracks best. A lead, not proof."""
    con = connect(vin)
    logs = logs_of(con, logs, "drive") or logs_of(con, None)
    ph = ",".join("?" * len(logs))
    ref = {}
    for r in refs(vin, pack):
        rows = con.execute(f"SELECT ts_ms, value FROM signals WHERE log IN ({ph}) AND ecu=? AND signal=? ORDER BY ts_ms", (*logs, r["ecu"], r["signal"])).fetchall()
        if len(rows) >= 8:
            ref[r["name"]] = ([x[0] for x in rows], [x[1] for x in rows])
    raw = defaultdict(list)
    for ecu, sig, t, v in con.execute(f"SELECT ecu, signal, ts_ms, value FROM signals WHERE log IN ({ph}) AND signal GLOB '[0-9A-F][0-9A-F][0-9A-F][0-9A-F]*.[bw][0-9][0-9]' ORDER BY ts_ms", logs):
        raw[(ecu, sig)].append((t, v))
    lines = [f"# Signal map (auto) — {vin} — logs: {', '.join(logs)}", "",
             "References: " + ", ".join(f"{k} (n={len(v[0])})" for k, v in ref.items()), "",
             "| ECU | item | n | distinct | min | max | class | best match (r) | 2nd (r) |", "|---|---|---|---|---|---|---|---|---|"]
    for (ecu, sig), pts in sorted(raw.items()):
        if ".w" in sig:
            continue
        vals = [v for _, v in pts]
        distinct = len(set(vals))
        cls = "constant" if distinct == 1 else "varying"
        if distinct > 3 and all(b >= a for a, b in zip(vals, vals[1:])):
            cls = "counter (rising)"
        if distinct == 1 and 0x21 <= vals[0] < 0x7F and vals[0] != 0x7C:
            cls = f"constant '{chr(int(vals[0]))}'"
        best = []
        if distinct > 1:
            w = sig.replace(".b", ".w")
            for csig, cpts in [(sig, pts)] + ([(w, raw[(ecu, w)])] if (ecu, w) in raw else []):
                for name, (rt, rv) in ref.items():
                    a, b = [], []
                    for t, v in cpts:
                        i = bisect.bisect_left(rt, t)
                        j = min((k for k in (i - 1, i) if 0 <= k < len(rt)), key=lambda k: abs(rt[k] - t))
                        if abs(rt[j] - t) <= 2500:
                            a.append(v)
                            b.append(rv[j])
                    r = _pearson(a, b)
                    if r is not None:
                        best.append((abs(r), r, name + (" (as word)" if csig != sig else "")))
            best.sort(reverse=True)
        fmt = lambda k: f"{best[k][2]} ({best[k][1]:+.2f})" if len(best) > k else ""
        lines.append(f"| {ecu} | {sig} | {len(vals)} | {distinct} | {min(vals):g} | {max(vals):g} | {cls} | {fmt(0)} | {fmt(1)} |")
    out = vdir(vin) / "reports" / "signal-map.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{out}  ({len(lines) - 6} bytes)")
    return out


def voice(vin, whisper_json, log, start, day, pack=None):
    """Store voice-note segments as events (kind 'voice') and print what the car did during each."""
    t0 = int(datetime.strptime(f"{day} {start}", "%Y-%m-%d %H:%M:%S").timestamp() * 1000)
    con = connect(vin)
    con.execute("DELETE FROM events WHERE log=? AND kind='voice'", (log,))
    rs = refs(vin, pack)[:8]
    print("| clock | audio | said | " + " | ".join(r["name"] for r in rs) + " |")
    print("|---|---|---|" + "---|" * len(rs))
    for s in json.loads(Path(whisper_json).read_text(encoding="utf-8"))["segments"]:
        a, b = t0 + int(s["start"] * 1000), t0 + int(s["end"] * 1000)
        text = s["text"].strip()
        con.execute("INSERT INTO events VALUES (?,?,?,?)", (a, log, "voice", text))
        cells = []
        for r in rs:
            v = [x for (x,) in con.execute("SELECT value FROM signals WHERE log=? AND ecu=? AND signal=? AND ts_ms BETWEEN ? AND ?",
                                           (log, r["ecu"], r["signal"], a - 1500, b + 1500))]
            cells.append(f"{min(v):.4g}..{max(v):.4g}" if v else "")
        print(f"| {datetime.fromtimestamp(a / 1000):%H:%M:%S} | {s['start']:.0f}s | {text[:90]} | " + " | ".join(cells) + " |")
    con.commit()
