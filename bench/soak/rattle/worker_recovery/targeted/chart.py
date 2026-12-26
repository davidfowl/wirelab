"""Render quiet RSS for each forward and reverse pair on one scale."""
import argparse
from math import ceil
from pathlib import Path

from bench.soak.dashboard.chart import INK, LINE, MUTED, text
from ..long_run.measure import PERIODS, PLAN
from ..report import read
from .replay import summarize

COLORS = {"baseline": "#07688b", "targeted": "#a94716"}


def marker(build, x, y):
    color = COLORS[build]
    if build == "baseline":
        return f'<circle cx="{x}" cy="{y}" r="4" fill="{color}"/>'
    return f'<rect x="{x-3}" y="{y-3:.2f}" width="6" height="6" fill="{color}"/>'


def render(folder):
    trials = summarize(folder)
    samples = list(read(folder, "samples.csv"))
    step = 8 * ceil(max(r["quiet_kib"] for r in samples) / (4 * 8 * 1024))
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 1000" width="960" height="1000"',
           ' role="img" aria-labelledby="title description" font-family="sans-serif">',
           '<title id="title">Native Rattle quiet resident memory after each upload period</title>',
           '<desc id="description">Eight pairs of fresh processes. The right column reverses the order of '
           'workloads and builds. Lines show quiet RSS. Peak labels include all busy and quiet samples.</desc>',
           '<rect width="960" height="1000" fill="white"/>',
           text(26, 34, "Native Rattle · Quiet RSS after each period (MiB)", size=22, color=INK, weight=600),
           text(26, 60, "Each period adds 24 uploads of 4 MiB and 84 checked GETs. Peaks include busy and quiet readings.")]
    for x, build, label in ((708, "baseline", "Ordinary"), (834, "targeted", "Targeted")):
        svg.extend([marker(build, x, 28), text(x + 12, 34, label, size=16, color=COLORS[build], weight=600)])

    for col, heading in enumerate(("Forward · ordinary first", "Reverse · targeted first")):
        x = 62 + col * 472
        svg.append(text(x, 96, heading, size=18, color=INK, weight=600))
        for row, work in enumerate(PLAN):
            y = 284 + 214 * row
            framing, mode = work.split("_")
            label = ("Fixed" if framing == "fixed" else "Chunked") + " · "
            label += "reuse sockets" if mode == "keep" else "rotate uploads"
            svg.extend([text(x, y - 154, label, size=15, color=INK, weight=600),
                        text(x + 255, y - 154, "Peak", "end")])
            for n in range(5):
                h = y - 32 * n
                svg.extend([text(x - 12, h + 5, step * n, "end"),
                            f'<path d="M{x} {h}h374" stroke="{LINE}"/>'])
            svg.append(f'<path d="M{x+187} {y-128}v128" stroke="{MUTED}" stroke-dasharray="4 4"/>')
            for n in range(PERIODS):
                svg.append(text(x + 34 * n, y + 22, n + 1, "middle"))
            for i, (build, color) in enumerate(COLORS.items()):
                # Replay checks the schedule. Select by build so the colors and
                # peak label order stay the same when execution order reverses.
                trial = [t for t in trials if t["work"] == work and t["build"] == build][col]
                peak = trial["observed_peak_kib"] / 1024
                svg.extend([marker(build, x + 267 + 62 * i, y - 159),
                            text(x + 316 + 62 * i, y - 154, f"{peak:.1f}", "end", 14, color, 600)])
                points = [(x + 34 * r["period"], round(y - 32 * r["quiet_kib"] / (step * 1024), 2))
                          for r in samples if r["start"] == trial["start"]]
                path = " ".join(f"{a},{b}" for a, b in points)
                svg.append(f'<polyline points="{path}" fill="none" stroke="{color}" stroke-width="2.5"/>')
                svg.extend(marker(build, a, b) for a, b in points)
    svg.extend([text(480, 982, "Period within a process   ·   Dashed line separates the six-period windows",
                     "middle", 15), "</svg>"])
    return "\n".join(svg) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    print(render(parser.parse_args().folder), end="")
