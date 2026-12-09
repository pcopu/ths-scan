"""The ths-scan log format: one exchange per line, optionally prefixed with T<unix-ms>.

    T1765234921123 7E2 7EA REQ 21 CE -> RSP 61 CE ...
    750/40 758 REQ 21 01 -> ERR timeout
"""
import re
from datetime import datetime
from pathlib import Path

LINE = re.compile(
    r"^(?:T(?P<t>\d{10,}) )?(?P<tx>[0-9A-F]{3})(?:/(?P<ext>[0-9A-F]{2}))? (?P<rx>[0-9A-F]{3}) "
    r"REQ (?P<req>[0-9A-F ]+?) -> (?P<kind>RSP|ERR|MISMATCH) ?(?P<rest>.*)$"
)
EVENT = re.compile(
    r"^(?:T(?P<t>\d{10,}) )?(?P<kind>RESYNC|IDLE|WAIT|FOUND-ITEM|PROBES-DONE|LOG-PLAN|VIN|PACK|## PHASE)\b ?(?P<text>.*)$"
)
DTC_PREFIX = "PCBU"


def dtc(b1: int, b2: int) -> str:
    return f"{DTC_PREFIX[b1 >> 6]}{(b1 >> 4) & 3}{b1 & 0xF:X}{b2 >> 4:X}{b2 & 0xF:X}"


def dtcs(rsp: bytes) -> list[str]:
    """Codes in a 43/47/4A (OBD) or 53 (Toyota KWP) reply: <sid+40> <count> <2 bytes each>."""
    return [dtc(rsp[2 + 2 * i], rsp[3 + 2 * i]) for i in range(rsp[1]) if 3 + 2 * i < len(rsp)] if len(rsp) > 1 else []


def file_time_ms(path: Path) -> int:
    m = re.search(r"(\d{8}-\d{6})", path.name)
    return int(datetime.strptime(m.group(1), "%Y%m%d-%H%M%S").timestamp() * 1000) if m else 0


def ecu_id(m) -> str:
    return m["tx"] + (f"/{m['ext']}" if m["ext"] else "")
