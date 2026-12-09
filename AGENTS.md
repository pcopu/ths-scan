# AGENTS.md — ths (Toyota Hybrid System diagnostics)

Read `README.md` (layout), then `packs/README.md` (pack format). For work on a particular car, read its journal:
`python -m ths journal --vin <VIN>` (file: `garage/<VIN>/journal.md`). This machine's settings (garage location,
scan computer) are in the untracked `ths.local.json`; how to reach the hardware is in the vehicle's journal.

## Hard rules

- **Read-only.** Use `rust/ths-scan` (its `allowed()` whitelist refuses clear, reset, session, security, write, IO
  control and routines). Never clear codes, run active tests or write to an ECU unless the owner explicitly approves
  that specific action in chat. Never widen the whitelist without that approval.
- Car parked, in P, in READY, ventilated, owner present.
- Never edit raw logs (`garage/<VIN>/raw/`). Regenerate everything else from them (`python -m ths ingest|decode`).
- Say what is evidence and what is inference; cite the log or journal line.

## Vehicle data and journals (untracked)

- Each vehicle has exactly **one journal file**: `garage/<VIN>/journal.md` (sections: Vehicle, Findings, Sessions).
  A new car gets one automatically (`ths-scan` on the scan computer, `python -m ths import|pull` on the PC).
- Every session: logs → `garage/<VIN>/raw/<date>/` (via `pull`/`import`), `python -m ths ingest`, then append what
  was done and seen to the journal (`python -m ths journal add "..."` or edit Findings/Sessions directly).
- Never commit anything from `garage/`, `ths.local.json` or `.env`: VINs, hosts, locations and owner notes stay local.

## Data packs (tracked)

- Car-model knowledge goes in `packs/<name>.json`, never in code: items and tiers, decoding rules, derived
  signals, references, chart panels, DTC texts. A new model starts with `ths-scan pack-new`.
- Decoding rules need a confidence (`confirmed`, `likely`, `possible`, `raw`) and a note with the evidence.
- Packs contain no VIN beyond the model prefix (`match.vin_prefix`, first 8 characters).

## Code layout

- `ths/` is modular: `workspace` (paths), `logfmt` (log lines), `packs` (pack loading/decoding), `ingest`,
  `decode`, `analyze`, `graph`, `journal`, `garage_io`, `cli`, `journeys`. Keep car-specific logic out of it.
- `rust/ths-scan` keeps everything car-specific in packs too; Mac shell scripts must have LF line endings.

## Testing — Tracer, no unit tests

- Use the **Tracer CLI** ([pcopu/tracerCLI](https://github.com/pcopu/tracerCLI); `tracer` on PATH, or
  `node <tracerCLI>/bin/tracer.mjs`) for test work. Do **not** add unit tests or a conventional test suite.
- Tests are CLI journeys in `ths/journeys.py`: each drives `python -m ths ...` like a user, in a temporary garage,
  with synthetic data only (no real VINs, logs or network). Run them with `tracer app -- test` (the app connection
  in `tracer.json` is `python -m ths`) or `python -m ths test`.
- When code is added, changed, moved or deleted: add or update the journey that exercises it, then keep the
  code → action → journey links current (`tracer link SRC:RANGE --action '...' --step ths/journeys.py:RANGE --why '...'`),
  run `tracer check` and `tracer report` and fix stale links (`tracer unlink ID`, then re-link). Never describe
  linked-line counts as coverage or as proof a test ran; report the real journey results.
- `ths-scan` journeys need the cable or a car; mark them as gaps instead of faking replies.
