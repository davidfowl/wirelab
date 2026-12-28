"""Plot physical memory after each quiet interval on a shared scale."""
from math import ceil

from bench.soak.dashboard.chart import INK, LINE, MUTED, text
from ..long_run.measure import PERIODS
from ..report import read
from .compare import HERE, replay

COLORS = {"baseline": "#10628b", "stage": "#b14817"}


def render(folder):
    runs = replay(folder)
    samples = list(read(folder, "samples.csv"))
    high = 16 * ceil(max(s["quiet_kib"] for s in samples) / 16384)
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 570" width="960" height="570">',
           '<title>Quiet RSS in matched upload trials with rotating sockets</title>',
           '<desc>Each panel pairs one ordinary start with one staged start over twelve periods.</desc>',
           '<rect width="960" height="570" fill="white"/>', '<g font-family="sans-serif">',
           text(28, 34, "Quiet resident memory (MiB)", size=22, color=INK, weight=600),
           text(28, 57, "24 uploads of 4 MiB and 84 checked GETs per period"),
           text(690, 34, "●  Ordinary", size=16, color=COLORS["baseline"], weight=600),
           text(820, 34, "■  Staged", size=16, color=COLORS["stage"], weight=600)]
    for pair in range(4):
        x, y = 64 + 470 * (pair % 2), 255 + 224 * (pair // 2)
        a, b = runs[2 * pair:2 * pair + 2]
        label = "Fixed" if a["work"] == "fixed_rotate" else "Chunked control"
        order = "ordinary first" if a["build"] == "baseline" else "staged first"
        svg.append(text(x, y - 163, f"{label} · {order}", size=17, color=INK, weight=600))
        for tick in range(0, high + 1, 16):
            height = round(y - tick * 140 / high, 2)
            svg.extend([text(x - 12, height + 5, tick, "end"),
                        f'<path d="M{x} {height}h374" stroke="{LINE}"/>'])
        svg.append(f'<path d="M{x+187} {y-140}v140" stroke="{MUTED}" stroke-dasharray="4 4"/>')
        for n in range(PERIODS):
            svg.append(text(x + 34 * n, y + 22, n + 1, "middle"))
        for trial in (a, b):
            color = COLORS[trial["build"]]
            readings = [s["quiet_kib"] for s in samples if s["start"] == trial["start"]]
            dots = [(x + i * 34, round(y - rss * 140 / (high * 1024), 2))
                    for i, rss in enumerate(readings)]
            points = " ".join(f"{u},{v}" for u, v in dots)
            svg.append(f'<polyline points="{points}" fill="none" stroke="{color}" stroke-width="2.5"/>')
            for u, v in dots:
                if trial["build"] == "baseline":
                    svg.append(f'<circle cx="{u}" cy="{v}" r="4" fill="{color}"/>')
                else:
                    svg.append(f'<rect x="{u-3}" y="{v-3:.2f}" width="6" height="6" fill="{color}"/>')
    svg.extend([text(480, 548, "Period within a process   ·   Dashed lines separate six-period windows",
                     "middle", 15), "</g>", "</svg>"])
    return "\n".join(svg) + "\n"


if __name__ == "__main__":
    print(render(HERE), end="")
