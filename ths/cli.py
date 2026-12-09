"""`python -m ths <command>` - PC-side tools for ths-scan logs. `python -m ths <command> --help` for details."""
import argparse
import sys
from datetime import datetime
from pathlib import Path

from ths import __version__


def _vin(a):
    from ths.workspace import resolve_vin
    return resolve_vin(getattr(a, "vin", None))


def cmd_vehicles(a):
    from ths.packs import pack_for_vin
    from ths.workspace import garage, journal_path, raw_logs, vins
    vs = vins()
    print(f"garage {garage()}")
    if not vs:
        print("no vehicles yet (`python -m ths import <log>` or `python -m ths pull`)")
    for v in vs:
        print(f"{v}  pack {pack_for_vin(v)}  logs {len(raw_logs(v))}  journal {'yes' if journal_path(v).exists() else 'no'}")


def cmd_journal(a):
    from ths import journal
    vin = _vin(a)
    if a.action == "add":
        journal.add(vin, " ".join(a.text), source=a.source)
        print(f"added to {journal.journal_path(vin)}")
    elif a.action == "path":
        print(journal.journal_path(vin))
    else:
        from ths.packs import pack_for_vin
        journal.ensure(vin, pack_for_vin(vin))
        lines = journal.journal_path(vin).read_text(encoding="utf-8").splitlines()
        print("\n".join(lines[-a.tail:] if a.tail else lines))


def cmd_import(a):
    from ths.garage_io import import_logs
    import_logs([Path(p) for p in a.logs], a.vin)


def cmd_pull(a):
    from ths.garage_io import pull
    pull(a.host, a.remote)


def cmd_ingest(a):
    from ths import ingest
    ingest.run(_vin(a), [Path(p) for p in a.logs] or None, a.pack, note=not a.no_journal)


def cmd_decode(a):
    from ths import decode
    decode.run(_vin(a), [Path(p) for p in a.logs] or None, a.pack)


def cmd_graph(a):
    from ths import graph
    graph.run(_vin(a), a.log, a.extra, a.highlight, a.pack)


def cmd_report(a):
    from ths import analyze
    analyze.summary(_vin(a), a.logs or None, a.pack)


def cmd_export(a):
    from ths import analyze
    sigs = [tuple(s.split(":", 1)) if ":" in s else s for s in a.signals.split(",")] if a.signals else None
    analyze.export(_vin(a), a.log, sigs, a.pack)


def cmd_correlate(a):
    from ths import analyze
    analyze.correlate(_vin(a), a.logs or None, a.pack)


def cmd_voice(a):
    from ths import analyze
    analyze.voice(_vin(a), a.whisper_json, a.log, a.start, a.date, a.pack)


def cmd_pack(a):
    from ths.packs import list_packs, load_pack
    if a.action == "list":
        for n in list_packs():
            pk = load_pack(n)
            print(f"{n:32} {pk.get('name', '')}")
        return
    pk = load_pack(a.name)
    items = pk.get("items", [])
    print(f"pack {pk.get('pack')} — {pk.get('name', '')}\nfile {pk['_path']}")
    print(f"VIN prefixes {pk.get('match', {}).get('vin_prefix', [])}; includes {pk.get('include', [])}")
    print(f"{len(pk.get('ecus', []))} ECUs, {len(items)} items, {len(pk['signals'])} signal rules, {len(pk['derived'])} derived, "
          f"{len(pk.get('charts', []))} chart panels, {len(pk['dtc_text'])} DTC texts")
    for e in pk.get("ecus", []):
        n = sum(1 for i in items if i["ecu"] == e["id"])
        print(f"  {e['id']:8} {n:4} items  {e.get('name', '')}")


def cmd_test(a):
    from ths import journeys
    return journeys.main(a.only)


def build() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="ths", description=__doc__)
    p.add_argument("--version", action="version", version=f"ths {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True, metavar="command")

    def cmd(name, fn, help, vin=True, pack=False):
        s = sub.add_parser(name, help=help, description=help)
        if vin:
            s.add_argument("--vin", help="vehicle (VIN, or a unique start/end of it); default: the only one in the garage")
        if pack:
            s.add_argument("--pack", help="data pack name or path (default: the pack matching the VIN, else packs/default.txt)")
        s.set_defaults(fn=fn)
        return s

    cmd("vehicles", cmd_vehicles, "list vehicles in the garage", vin=False)
    s = cmd("journal", cmd_journal, "show or append to the vehicle's journal (garage/<VIN>/journal.md)")
    s.add_argument("action", nargs="?", choices=["show", "add", "path"], default="show")
    s.add_argument("text", nargs="*")
    s.add_argument("--tail", type=int, default=0, help="show only the last N lines")
    s.add_argument("--source", default="note", help="tag for an added entry (default: note)")
    s = cmd("import", cmd_import, "copy logs into garage/<VIN>/raw/<date>/ (VIN from the log, or --vin)")
    s.add_argument("logs", nargs="+")
    s = cmd("pull", cmd_pull, "copy logs and journal lines from the scan computer's garage (scp)", vin=False)
    s.add_argument("--host", help="user@host (default: scan_host in ths.local.json or $THS_SCAN_HOST)")
    s.add_argument("--remote", default="camry/garage", help="garage path on the scan computer (default: camry/garage)")
    s = cmd("ingest", cmd_ingest, "decode logs into garage/<VIN>/ths.db (default: every raw log of the vehicle)", pack=True)
    s.add_argument("logs", nargs="*")
    s.add_argument("--no-journal", action="store_true", help="do not add 'ingested' lines to the journal")
    s = cmd("decode", cmd_decode, "per-log CSVs in garage/<VIN>/decoded/", pack=True)
    s.add_argument("logs", nargs="*")
    s = cmd("graph", cmd_graph, "interactive HTML chart of a log (panels from the pack's charts)", pack=True)
    s.add_argument("log", nargs="?", help="log file name (default: newest drive log)")
    s.add_argument("extra", nargs="*", help="extra signals as panels, e.g. 21CF.w05 (SQL LIKE patterns allowed)")
    s.add_argument("--highlight", help="text in a signal name to draw in red, e.g. hv.block07")
    s = cmd("report", cmd_report, "summary per log: DTCs, reference signals, argmin counts", pack=True)
    s.add_argument("logs", nargs="*")
    s = cmd("export", cmd_export, "wide CSV of one log (default columns: the pack's references)", pack=True)
    s.add_argument("log")
    s.add_argument("--signals", help="comma list, each 'signal' or 'ECU:signal'; the first sets the row rate")
    s = cmd("correlate", cmd_correlate, "map unknown bytes to the reference signal they track best", pack=True)
    s.add_argument("logs", nargs="*")
    s = cmd("voice", cmd_voice, "align a Whisper transcript (JSON) with a log and store it as events", pack=True)
    s.add_argument("whisper_json")
    s.add_argument("log")
    s.add_argument("start", help="clock time the recording started, HH:MM:SS")
    s.add_argument("--date", default=datetime.now().strftime("%Y-%m-%d"))
    s = cmd("pack", cmd_pack, "list packs or show one", vin=False)
    s.add_argument("action", choices=["list", "show"])
    s.add_argument("name", nargs="?")
    s = cmd("test", cmd_test, "run the CLI journeys (end-to-end, synthetic data, temporary garage)", vin=False)
    s.add_argument("only", nargs="*", help="journey names to run (default: all)")
    return p


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = build()
    a, rest = parser.parse_known_args(argv)
    if rest:  # words after an option, e.g. `journal add --vin X block 7 replaced`
        if a.cmd != "journal" or any(r.startswith("--") for r in rest):
            parser.error(f"unrecognized arguments: {' '.join(rest)}")
        a.text += rest
    return a.fn(a) or 0


if __name__ == "__main__":
    sys.exit(main())
