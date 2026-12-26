"""Static small multiples for one server, in chronological attempt order."""
from math import isfinite

METRICS = (
    ("rate", "Served per busy second"),
    ("p99", "Worst period p99 (ms)"),
    ("peak", "Peak RSS (MiB)"),
    ("growth", "Quiet RSS growth (%)"),
)
LEFT, RIGHT = 274, 804
INK, MUTED, LINE = "#142e46", "#485e73", "#d6e0e8"
SYMBOLS = {
    "pass": '<circle r="4" fill="#007665"/>',
    "fail": '<path d="M0 -6 6 5H-6Z" fill="#b53d16"/>',
    "incomplete": '<path d="M-4 -4 4 4M-4 4 4 -4" stroke="#596576" stroke-width="2.5"/>',
}


def text(x, y, label, anchor="start", size=14, color=MUTED, weight=400):
    return (f'<text x="{x}" y="{y}" text-anchor="{anchor}" font-size="{size}" '
            f'font-weight="{weight}" fill="{color}">{label}</text>')


def marker(x, y, status):
    return f'<g transform="translate({x} {y})">{SYMBOLS[status]}</g>'


def values(row):
    data = row["metrics"]
    if row["status"] == "incomplete" or data is None:
        return None
    if not all(type(data.get(key)) in (int, float) and isfinite(data[key]) for key, _ in METRICS):
        raise ValueError("expected four finite measurements")
    return data


def number(value):
    # Use significant digits so a small change need not round to zero.
    return f"{value:,.5g}"


def lane(key, label, top, samples):
    yield text(20, top + 29, label, size=15, color=INK, weight=600)
    latest = samples[-1][2] if samples else None
    yield text(940, top + 30, number(latest[key]) if latest else "—", "end", 18, INK, 600)
    data = [metrics[key] for _, _, metrics in samples if metrics]
    if not data:
        yield text((LEFT + RIGHT) // 2, top + 29, "No complete samples", "middle")
        return

    low, high = min(data), max(data)
    for y, value in ([(24, high)] if high == low else [(0, high), (48, low)]):
        yield text(LEFT - 16, top + y + 5, number(value), "end", 13)
        yield f'<path d="M{LEFT} {top+y}H{RIGHT}" stroke="{LINE}"/>'

    # Draw segments before the markers, resetting at every missing measurement.
    previous = None
    points = []
    for x, status, metrics in samples:
        if metrics is None:
            previous = None
            continue
        offset = 24 if high == low else 48 * (high - metrics[key]) / (high - low)
        y = round(top + offset, 2)
        if previous is not None:
            yield f'<line x1="{previous[0]}" y1="{previous[1]}" x2="{x}" y2="{y}" stroke="#457da0" stroke-width="2"/>'
        points.append(marker(x, y, status))
        previous = x, y
    yield from points


def render(series):
    """Render attempts in input order. The caller selects the server and window."""
    n = len(series)
    samples, names, descriptions = [], [], []
    for i, row in enumerate(series):
        name = f'Run {row["run"]:d} · attempt {row["attempt"]:d}'
        names.append(name)
        status = row["status"]
        if status not in SYMBOLS:
            raise ValueError("unknown attempt status")
        x = (LEFT + RIGHT) // 2 if n == 1 else round(LEFT + (RIGHT - LEFT) * i / (n - 1), 2)
        metrics = values(row)
        samples.append((x, status, metrics))
        detail = ", ".join(f"{label} {number(metrics[key])}" for key, label in METRICS) if metrics else "no data"
        descriptions.append(f"{name}, {status}, {detail}.")

    title = f'{n} soak attempt{"s" if n != 1 else ""}'
    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="960" height="428" viewBox="0 0 960 428" '
        'role="img" aria-labelledby="title description" font-family="Arial, sans-serif">',
        f'<title id="title">{title}, oldest to newest</title>',
        f'<desc id="description">{" ".join(descriptions) or "No attempts yet."}</desc>',
        f'<rect x="1" y="1" width="958" height="426" rx="12" fill="#fff" stroke="{LINE}"/>',
        text(20, 32, title, size=18, color=INK, weight=600),
        text(20, 61, "Oldest to newest"),
        text(940, 61, "Latest", "end", 14, INK, 600),
    ]
    for x, status in zip((LEFT, 425, 575), SYMBOLS):
        count = sum(s == status for _, s, _ in samples)
        svg.extend([marker(x, 26, status), text(x + 14, 31, f"{status.capitalize()} ({count})")])
    any_data = any(metrics is not None for _, _, metrics in samples)
    for x, status, metrics in samples:
        svg.append(marker(x, 56, status))
        if any_data and metrics is None:
            svg.append(f'<path d="M{x} 74V390" stroke="{LINE}" stroke-width="7" stroke-dasharray="4 4"/>')
    for i, (key, label) in enumerate(METRICS):
        svg.append(f'<path d="M18 {74+i*82}h924" stroke="{LINE}"/>')
        svg.extend(lane(key, label, 91 + i * 82, samples))
    if n == 1:
        svg.append(text(samples[0][0], 412, names[0], "middle"))
    elif n:
        svg.extend([text(LEFT, 412, names[0]), text(RIGHT, 412, names[-1], "end")])
    return "\n".join([*svg, "</svg>", ""])
