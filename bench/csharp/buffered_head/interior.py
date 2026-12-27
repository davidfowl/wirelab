"""Attribute only matched tasks between two strictly interior Linux samples."""
from bench.scale.kestrel.dated.report import positive, require


def inside(span, wall, point):
    return wall <= span and span - wall < point["before"] < point["after"] < wall


def progress(w):
    span, wall = w["span"], w["wall_ns"]
    require(positive(span) and positive(wall) and
            wall <= span <= w["done"]["before"] - w["go"]["after"], "scope")
    snapshots = []
    prior = {}
    end = clock = 0
    for sample in w["points"]:
        first, last = sample["before"], sample["after"]
        require(positive(first) and positive(last) and end < first < last < span, "order")
        require(positive(sample["cpu"]) and clock <= sample["cpu"] <= w["lifetime_ns"], "process")
        end, clock = last, sample["cpu"]
        tasks = {}
        for key, role, cpu, wait in sample["tasks"]:
            require(role in ("jit", "watch") and key not in tasks and
                    all(type(k) is int and k >= 0 for k in (key, cpu, wait)), "task")
            if key in prior:
                name, ran, waited = prior[key]
                require(name == role and ran <= cpu and waited <= wait, "thread counter")
            prior[key] = tasks[key] = (role, cpu, wait)
        if inside(span, wall, sample):
            snapshots.append((clock, tasks))
    if len(snapshots) < 2:
        return None
    delta = snapshots[-1][0] - snapshots[0][0]
    require(delta <= w["server"]["cpu_ns"], "inner clock")
    result = dict(samples=len(snapshots), process=delta)
    for role in ("jit", "watch"):
        sets = [{k for k, row in tasks.items() if row[0] == role} for _, tasks in snapshots]
        matched = set.intersection(*sets)
        result[role] = dict(matched=len(matched), unmatched=len(set.union(*sets) - matched),
                            cpu=sum(snapshots[-1][1][k][1] - snapshots[0][1][k][1] for k in matched),
                            wait=sum(snapshots[-1][1][k][2] - snapshots[0][1][k][2] for k in matched))
    return result
