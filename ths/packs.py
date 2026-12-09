"""Vehicle data packs: what to read from a car and how to decode it.

A pack is a JSON file in packs/ (see packs/README.md). This module loads a pack (plus the packs it
includes) and decodes ECU replies into named signals, so the tools are not tied to one car.

    from ths.packs import load_pack, Decoder
    dec = Decoder(load_pack("toyota-camry-hybrid-2008"))
    for name, value, unit in dec.decode("7E2", bytes.fromhex("21CE"), reply_bytes): ...
"""
import fnmatch
import json
import statistics as st
from pathlib import Path

from ths.workspace import ROOT

PACK_DIR = ROOT / "packs"
_cfg = PACK_DIR / "default.txt"
DEFAULT_PACK = _cfg.read_text().strip() if _cfg.exists() else "obd2-generic"


def list_packs():
    return sorted(p.stem for p in PACK_DIR.glob("*.json"))


def pack_for_vin(vin):
    """Name of the pack whose match.vin_prefix fits this VIN, else the default pack."""
    for name in list_packs():
        pk = json.loads((PACK_DIR / f"{name}.json").read_text(encoding="utf-8"))
        if any(vin and vin.startswith(pre) for pre in pk.get("match", {}).get("vin_prefix", [])):
            return name
    return DEFAULT_PACK


def load_pack(name_or_path=None, _seen=None):
    """Load a pack by name (packs/<name>.json) or path; included packs are merged in (pack wins)."""
    name_or_path = name_or_path or DEFAULT_PACK
    p = Path(name_or_path)
    if not p.suffix:
        p = PACK_DIR / f"{name_or_path}.json"
    pack = json.loads(p.read_text(encoding="utf-8"))
    _seen = _seen or set()
    _seen.add(pack.get("pack"))
    merged = {"signals": [], "derived": [], "dtc_text": {}, "mirror": [], "raw_dump": [], "ecus": [], "items": [], "charts": [], "references": []}
    for inc in pack.get("include", []):
        if inc in _seen:
            continue
        sub = load_pack(inc, _seen)
        for k in ("signals", "derived", "mirror", "raw_dump", "ecus", "items", "charts", "references"):
            merged[k] += sub.get(k, [])
        merged["dtc_text"].update(sub.get("dtc_text", {}))
    out = dict(pack)
    for k in ("signals", "derived", "mirror", "raw_dump", "ecus", "items", "charts", "references"):
        out[k] = merged[k] + pack.get(k, [])
    out["dtc_text"] = {**merged["dtc_text"], **pack.get("dtc_text", {})}
    out["_path"] = str(p)
    return out


def _field(data: bytes, start: int, length: int, s: dict):
    if start + length > len(data):
        return None
    raw = int.from_bytes(data[start:start + length], "big")
    if s.get("signed") and raw >= 1 << (8 * length - 1):
        raw -= 1 << (8 * length)
    if "mask" in s:
        raw &= s["mask"]
    if "bit" in s:
        raw = (raw >> s["bit"]) & 1
    v = (raw + s.get("add", 0)) * s.get("scale", 1)
    return round(v, 6) if isinstance(v, float) else v


class Decoder:
    def __init__(self, pack):
        self.pack = pack
        self.by_key = {}
        for s in pack["signals"]:
            self.by_key.setdefault((s["ecu"], s["req"].upper()), []).append(s)
        self.mirror = pack.get("mirror", [])
        self.raw_dump = {x.upper() for x in pack.get("raw_dump", [])}
        self.derived = pack.get("derived", [])
        self.dtc_text = pack.get("dtc_text", {})
        self.ecu_names = {e["id"]: e.get("name", "") for e in pack.get("ecus", [])}

    def _apply(self, sigs, data, suffix=""):
        for s in sigs:
            n = s.get("repeat", 1)
            for k in range(n):
                v = _field(data, s["start"] + k * s.get("stride", 0), s["len"], s)
                if v is None:
                    continue
                name = s["name"].format(n=k + 1) if n > 1 else s["name"]
                yield name + suffix, v, s.get("unit", "")

    def decode(self, ecu: str, req: bytes, rsp: bytes):
        """Yield (signal, value, unit) for one positive reply."""
        if not rsp or rsp[0] != (req[0] + 0x40) & 0xFF:
            return
        reqhex = req.hex().upper()
        hdr = 3 if req[0] == 0x22 else 2  # 62 DID_hi DID_lo | 61 LID | 41 PID
        data = rsp[hdr:]
        out = []
        for key in ((ecu, reqhex), ("*", reqhex)):
            out += list(self._apply(self.by_key.get(key, []), data))
        for m in self.mirror:
            if ecu in m["ecus"] and reqhex[:2] == m["from"] and len(req) > 1 and req[1] <= int(m["max"], 16):
                key = ("*", m["as"] + reqhex[2:])
                out += list(self._apply(self.by_key.get(key, []), data, m.get("suffix", "")))
        if reqhex[:2] in self.raw_dump:
            tag = reqhex
            out += [(f"{tag}.b{i:02d}", b, "") for i, b in enumerate(data)]
            out += [(f"{tag}.w{i:02d}", (data[i] << 8) | data[i + 1], "") for i in range(len(data) - 1)]
        yield from out
        yield from self._derive(out)

    def _derive(self, vals):
        """Derived signals, in pack order; each can use the ones before it."""
        d = {n: v for n, v, _ in vals}
        for name, v, unit in self._derive_rules(d):
            d[name] = v
            yield name, v, unit

    def _derive_rules(self, d):
        for r in self.derived:
            if isinstance(r["of"], list):
                xs = [d.get(x) for x in r["of"]]
                if None in xs:
                    continue
            else:
                names = sorted(n for n in d if fnmatch.fnmatchcase(n, r["of"]))
                xs = [d[n] for n in names]
                if not xs:
                    continue
            fn, unit = r["fn"], r.get("unit", "")
            if fn == "sum":
                yield r["name"], round(sum(xs), 2), unit
            elif fn == "spread":
                yield r["name"], round(max(xs) - min(xs), 3), unit
            elif fn == "argmin1":
                yield r["name"], xs.index(min(xs)) + 1, unit
            elif fn == "minus_median":
                for k, x in enumerate(xs):
                    yield r["name"].format(n=k + 1), round(x - st.median(xs[:k] + xs[k + 1:]), 3), unit
            elif fn == "product":
                p = 1
                for x in xs:
                    p *= x
                yield r["name"], round(p * r.get("scale", 1), 2), unit
