# Vehicle data packs

A data pack is one JSON file that tells `ths-scan` **what to read** from a car and tells the Python tools **how to
decode it**. The 2008 Camry Hybrid is one pack; another Toyota hybrid gets its own.

| File | What it is |
|---|---|
| `obd2-generic.json` | Standard OBD-II mode 01 PIDs (any car); included by the others |
| `toyota-camry-hybrid-2008.json` | 2008 Camry Hybrid (AHV40): 291 items, HV battery and hybrid decoding learned 2026-12-08 |
| `default.txt` | Name of the pack used when none is given |

On the Mac the packs live in `~/camry/packs/` (or `$THS_PACKS`). Copy them back here after a session in which
discovery added items.

## Making a pack for another car

```
ths-scan pack-new prius-2010 --name "2010 Toyota Prius"        # full scan: IDs 700-7F7, gateway 750, 0x21 01-FF
ths-scan pack-new prius-2010 --quick                           # only the usual Toyota IDs (much faster)
ths-scan log --pack prius-2010                                 # log with it; new finds are added to it
ths-scan log --pack auto                                       # pick the pack whose VIN prefix matches the car
ths-scan pack-show --pack prius-2010                           # summary (no cable)
```

`pack-new` is read-only. It reads the VIN, finds every request ID that answers (tester-present, read-DTCs or the OBD
bitmap), sweeps the body gateway's sub-addresses, lists the supported OBD PIDs, and probes every 0x21 local id twice.
It then writes a pack with `items` filled in and empty `signals`, ready for decoding work. The core tier
(`every`) is set to speed, rpm and load on the first ECU that has them; promote others by editing `tier`.

## Format

```jsonc
{
  "pack": "toyota-camry-hybrid-2008",          // id (file name)
  "name": "2008 Toyota Camry Hybrid ...",
  "include": ["obd2-generic"],                  // packs merged in (their signals, dtc_text, ...)
  "match": {"vin_prefix": ["4T1BB46K"]},        // for `--pack auto`
  "ecus": [{"id": "7E2", "name": "Hybrid control"}, {"id": "750/40", "name": "Main body (gateway sub-address 40)"}],
  "dtc": {"req": "13", "ecus": ["7E2", "7E0", "7B0"]},
  "discover": {"service": "21", "from": "01", "to": "FF", "ecus": ["7E2", "..."]},
  "items": [{"ecu": "7E2", "req": "21CE", "tier": "every"}],   // tier: every | frequent (1/3) | rotation
  "signals": [                                  // decoding (tools/packs.py)
    {"ecu": "7E2", "req": "21CE", "name": "hv.block{n:02d}", "start": 3, "len": 2, "add": -32768, "scale": 0.01,
     "repeat": 17, "stride": 2, "unit": "V", "confidence": "confirmed"}
  ],
  "derived": [{"name": "hv.pack_sum", "fn": "sum", "of": "hv.block??"}],   // sum | spread | argmin1 | minus_median | product
  "mirror": [{"ecus": ["7E0"], "from": "21", "as": "01", "max": "4E"}],  // Toyota: 0x21 ids 01-4E = OBD PIDs
  "raw_dump": ["21", "22"],                     // store every byte/word of these services for correlation
  "dtc_text": {"P3017": "HV battery block 7 becomes weak"}
}
```

Signal value = (big-endian `len` bytes at `start` of the reply data [signed if `signed`], `mask`/`bit` if given,
`+ add`) × `scale`. Reply data starts after the echo bytes (`61 CE` → byte 0 is the first data byte; `62 F1 90`
for service 22). `{n}` in a name is the repeat index from 1. Only read-only services ever reach the car: the
scanner's whitelist refuses anything else, whatever a pack says.

### Analysis keys (used by `python -m ths`)

```jsonc
  "references": [{"name": "pack_V", "ecu": "7E2", "signal": "hv.pack_sum"}],   // report, correlate, voice columns
  "charts": [{"title": "HV block voltages (V)", "left": [{"signal": "hv.block__", "ecu": "7E2"}],
              "right": [], "dim": false}]                                      // ths graph panels; signal = SQL LIKE
```

Included packs' references and charts come first. `ths graph --highlight TEXT` draws matching traces red (and greys
the rest in panels marked `"dim": true`), so a car's weak block is a command-line choice, not part of the pack.
