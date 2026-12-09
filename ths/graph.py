"""Interactive chart of one log (plotly HTML: zoom, pan, hover, shared time axis).

Panels come from the data pack's "charts" list (packs/README.md); extra signals become extra panels.
`--highlight hv.block07` draws matching traces thick red and greys their siblings in "dim" panels.
Output: garage/<VIN>/reports/<log>.html
"""
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from ths.ingest import connect
from ths.packs import load_pack, pack_for_vin
from ths.workspace import vdir


def series(con, log, like, ecu=None):
    q = "SELECT signal, ts_ms, value FROM signals WHERE log=? AND signal LIKE ?" + (" AND ecu=?" if ecu else "") + " ORDER BY ts_ms"
    out = defaultdict(lambda: ([], []))
    for sig, t, v in con.execute(q, (log, like, ecu) if ecu else (log, like)):
        out[sig][0].append(datetime.fromtimestamp(t / 1000))
        out[sig][1].append(v)
    return out


def latest_log(con, kind=None):
    q = "SELECT log FROM logs" + (" WHERE kind=?" if kind else "") + " ORDER BY first_ms DESC LIMIT 1"
    r = con.execute(q, (kind,) if kind else ()).fetchone()
    if not r:
        raise SystemExit("no logs in the database yet: run `python -m ths ingest` first")
    return r[0]


def run(vin: str, log: str | None = None, extra: list[str] = (), highlight: str | None = None, pack: str | None = None) -> Path:
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots

    con = connect(vin)
    if not log:
        log = latest_log(con, "drive") if con.execute("SELECT 1 FROM logs WHERE kind='drive'").fetchone() else latest_log(con)
    charts = [c for c in load_pack(pack or pack_for_vin(vin)).get("charts", [])] + [
        {"title": f"extra: {s}", "left": [{"signal": s}]} for s in extra]
    fig = make_subplots(rows=len(charts), cols=1, shared_xaxes=True, vertical_spacing=0.02,
                        subplot_titles=[c["title"] for c in charts], specs=[[{"secondary_y": True}]] * len(charts))
    for row, c in enumerate(charts, 1):
        for side in ("left", "right"):
            for spec in c.get(side, []):
                found = sorted(series(con, log, spec["signal"], spec.get("ecu")).items())
                for sig, (x, y) in found:
                    y = [v * spec.get("scale", 1) for v in y]
                    hot = bool(highlight) and highlight in sig
                    line = dict(color="red", width=2) if hot else (dict(color="lightgray", width=1) if c.get("dim") and highlight else dict(width=1))
                    fig.add_trace(go.Scattergl(x=x, y=y, mode="lines", name=spec.get("label") if spec.get("label") and len(found) == 1 else sig,
                                               line=line, showlegend=hot or not c.get("dim")), row=row, col=1, secondary_y=side == "right")
    voice = con.execute("SELECT ts_ms, text FROM events WHERE log=? AND kind='voice' ORDER BY ts_ms", (log,)).fetchall()
    if voice and charts:
        fig.add_trace(go.Scatter(x=[datetime.fromtimestamp(t / 1000) for t, _ in voice], y=[0] * len(voice),
                                 mode="markers", marker=dict(symbol="triangle-up", size=12, color="black"),
                                 name="driver said", hovertext=[x for _, x in voice], hoverinfo="text+x"), row=1, col=1)
    fig.update_layout(height=320 * max(1, len(charts)), title=f"{vin} — {log}", hovermode="x unified", template="plotly_white")
    out = vdir(vin) / "reports" / (Path(log).stem + ".html")
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.write_html(out, include_plotlyjs="cdn")
    print(out)
    return out
