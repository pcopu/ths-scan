# ths — Toyota Hybrid System diagnostics

Read-only diagnostics and long-running data logging for Toyota hybrids over a cheap **Mini-VCI** (J2534) cable, with
the car-specific knowledge kept in **data packs**. It was built to track down a failing hybrid battery block on a 2008
Camry Hybrid, and that car's pack (`packs/toyota-camry-hybrid-2008.json`) is the most complete one so far.

```
car ── Mini-VCI ── scan computer (macOS/Linux)          PC (Windows/macOS/Linux)
                   ths-scan log / pack-new   ──pull──▶  python -m ths ingest / graph / report ...
                   $THS_HOME/garage/<VIN>/               garage/<VIN>/journal.md, raw/, ths.db, reports/
```

## Layout

| Path | Tracked | What it is |
|---|---|---|
| `rust/ths-scan/` | yes | The scanner: `log` (continuous recording), `pack-new` (build a pack by scanning a car), `pack-show`, one-shot `obd`/`modules`/`hybrid` scans. Every request passes a read-only whitelist. |
| `rust/cable-check/` | yes | Cable handshake and firmware check, no car traffic. |
| `rust/patches/` | yes | Patch for [rmvci](https://github.com/FletcherD/rmvci) (minimum 100 ms adapter poll, needed on macOS). |
| `packs/` | yes | Vehicle data packs: what to read, how often, how to decode it, chart panels. See [packs/README.md](packs/README.md). |
| `ths/` | yes | PC-side Python package, one CLI: `python -m ths --help`. |
| `scripts/mac/` | yes | Start/stop a recording on the scan computer; build and setup helpers. |
| `usb-stick/` | yes | Fallback: a Lubuntu USB stick for the scan computer. |
| `garage/<VIN>/` | **no** | Everything about one vehicle: `journal.md` (its single journal file), `raw/` logs, `decoded/`, `ths.db`, `reports/`. |
| `ths.local.json` | **no** | This machine's settings: `{"garage": "E:/ths/garage", "scan_host": "user@scan-mac"}`. |

The garage is never committed: it holds VINs, locations and owner notes. Packs are committed: they describe a model,
not a car.

## Quick start

On the scan computer (macOS or Linux, Rust installed):

```sh
mkdir -p ~/camry && cd ~/camry
git clone https://github.com/FletcherD/rmvci && (cd rmvci && git apply <repo>/rust/patches/rmvci-macos-min-poll.patch)
cp -r <repo>/rust/ths-scan <repo>/packs . && cp <repo>/scripts/mac/drive-log-*.sh .
(cd ths-scan && cargo build --release)
./drive-log-start.sh --list                 # what would be read (no cable traffic)
./drive-log-start.sh 30 --pack auto         # record 30 minutes, pack chosen by VIN
./drive-log-stop.sh
ths-scan/target/release/ths-scan pack-new prius-2010 --name "2010 Prius"   # new car: build its pack
```

On the PC (Python 3.10+, `pip install plotly` for charts):

```sh
python -m ths pull                          # logs + journal lines from the scan computer, filed by VIN
python -m ths vehicles
python -m ths ingest                        # decode into garage/<VIN>/ths.db with the VIN's pack
python -m ths report                        # DTCs and key signals per log
python -m ths graph --highlight hv.block07  # interactive chart
python -m ths journal add "replaced block 7 today"
python -m ths test                          # the CLI journeys (this project's tests)
```

## Safety

Read-only by design: `ths-scan` refuses clear-codes, resets, sessions, security access, writes, IO control and
routines in code, whatever a pack says. Scan with the car parked, in P, in READY, ventilated, owner present. Logging
while driving is the owner's decision; nothing here changes how the car behaves.

## Testing

There are no unit tests. Tests are end-to-end **CLI journeys** (`ths/journeys.py`) run through the public CLI with
synthetic logs in a temporary garage, and the code is mapped to those journeys with
[Tracer](https://github.com/pcopu/tracerCLI): `tracer app -- test`, `tracer report`, `tracer check`. See AGENTS.md.
