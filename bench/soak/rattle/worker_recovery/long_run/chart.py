"""Render the quiet readings on one scale, with a divider between the two halves."""
import argparse
from math import ceil
from pathlib import Path

from bench.soak.dashboard.chart import INK, LINE, MUTED, text
from ..report import read
from .measure import PERIODS, PLAN
from .replay import summarize

COLORS = ("#07688b", "#a94716")


def render(folder):
    trials = summarize(folder)
    samples = list(read(folder, "samples.csv"))
    top = 16 * ceil(max(r["quiet_kib"] for r in samples) / (16 * 1024))
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 584" width="960" height="584">',
           '<title>Native Rattle quiet resident memory after equal work</title>',
           '<desc>Two fresh processes for each workload. The dashed line separates periods six and seven.</desc>',
           '<rect width="960" height="584" fill="white"/>', '<g font-family="sans-serif">',
           text(28, 35, "Quiet resident memory (MiB)", size=22, color=INK, weight=600),
           text(28, 58, "Each period adds 24 uploads of 4 MiB and 84 checked GETs.")]
    for i, label in enumerate(("●  First run", "■  Repeat")):
        svg.append(text(694 + i * 125, 37, label, size=16, color=COLORS[i], weight=600))
    for i, work in enumerate(PLAN):
        x, y = 64 + 468 * (i % 2), 265 + 230 * (i // 2)
        framing, mode = work.split("_")
        label = ("Fixed length" if framing == "fixed" else "Chunked") + " · "
        label += "reuse connections" if mode == "keep" else "rotate uploads"
        svg.append(text(x, y - 160, label, size=17, color=INK, weight=600))
        for tick in range(0, top + 1, 16):
            h = round(y - 136 * tick / top, 2)
            svg.extend([text(x - 12, h + 5, tick, "end"),
                        f'<path d="M{x} {h}h374" stroke="{LINE}"/>'])
        svg.append(f'<path d="M{x+187} {y-136}v136" stroke="{MUTED}" stroke-dasharray="4 4"/>')
        for n in range(PERIODS):
            svg.append(text(x + 34 * n, y + 22, n + 1, "middle"))
        runs = [r for r in trials if r["work"] == work]
        for trial, color in zip(runs, COLORS, strict=True):
            quiet = [r["quiet_kib"] for r in samples if r["start"] == trial["start"]]
            points = [(x + 34 * n, round(y - 136 * rss / (top * 1024), 2)) for n, rss in enumerate(quiet)]
            path = " ".join(f"{a},{b}" for a, b in points)
            svg.append(f'<polyline points="{path}" fill="none" stroke="{color}" stroke-width="2.5"/>')
            for a, b in points:
                shape = (f'<circle cx="{a}" cy="{b}" r="4" fill="{color}"/>' if color == COLORS[0] else
                         f'<rect x="{a-3}" y="{b-3:.2f}" width="6" height="6" fill="{color}"/>')
                svg.append(shape)
    svg.extend([text(480, 561, "Period within a process   ·   Dashed line separates the two six-period windows",
                     "middle", 15), "</g>", "</svg>"])
    return "\n".join(svg) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    print(render(parser.parse_args().folder), end="")
