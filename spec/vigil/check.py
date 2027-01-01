"""What the recorded runs of our servers must show, asked of the built tool.

    python3 spec/vigil/check.py            # after vigil/bin/vigil is built

These were tests inside Vigil's own test file. They are evidence about
WireLab's servers, so they live here and use the tool as anyone would."""
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
CORE = HERE.parent.parent / "vigil"
VIGIL = CORE / "bin" / "vigil"


def vigil(*args):
    """Whether the tool was satisfied, and what it printed."""
    done = subprocess.run([VIGIL, *map(str, args)], capture_output=True, text=True, timeout=300)
    return done.returncode == 0, done.stdout + done.stderr


def judge(model, trace, unit="ns"):
    return vigil("judge", model, trace, "--unit", unit)


def judge_text(model, text, unit="ns"):
    with tempfile.NamedTemporaryFile("w", suffix=".trace") as file:
        file.write(text)
        file.flush()
        return judge(model, file.name, unit)


def count(text, part):
    return text.count(part)


def shutdown():
    """Five recorded stops of each of four servers meet the shutdown scenario,
    and five controls of each miss its budget."""
    for server in ["c17", "blood", "csharp", "rattle"]:
        ok, text = judge(CORE / "models/shutdown.vigil", HERE / f"traces/shutdown_{server}.trace")
        assert ok, text
        assert count(text, "every property holds") == 5, server
        assert count(text, "violates conformance, gone_in_time (as recorded) (5 of 7 properties judged)") == 5, server


def reuse():
    """Three servers meet the reuse scenario on its four schedules, and each
    mistake is refused on its own."""
    model = CORE / "models/reuse.vigil"
    ok, text = judge(model, HERE / "traces/reuse.trace")
    assert ok, text
    assert count(text, "every property holds") == 21
    assert count(text, "(as recorded)") == 3
    # A reply that repeats another request's target is refused.
    ok, text = judge_text(model, 'trace "wrong"\n  from scenario 2 seed 0\n  reply(1, 1) 0\n  mismatched(1, 2) 10\n  reply(1, 3) 20\n')
    assert not ok and "no_reply_to_another_request" in text


def observing(path, names, stamped=""):
    """The text of a trace file, with each trace saying which marks its recorder could see,
    and optionally how closely its stamps follow what they record."""
    lines = r"\1\n  observes " + names + (r"\n  stamped within " + stamped if stamped else "")
    return re.sub(r"(?m)^(  from scenario \d+ seed \d+)$", lines, path.read_text())


def runs_of_the_scenario(model, text):
    """For each trace: its title, whether it is a run of its scenario, and why not."""
    _, out = judge_text(model, text)
    found = []
    for block in re.split(r"(?m)^(?=ok  |FAIL)", out)[1:]:
        title = block.split(":", 1)[0][5:]
        why = re.search(r"conformance: 1 times; first: (.*)", block)
        found.append((title, "a run of the scenario" in block, why.group(1) if why else ""))
    return found


def replay():
    """Is each recording a run of its scenario at all"""
    # Reuse says what it observes in the file itself. Every real run is one of
    # the scenario's, and each control is refused at the mark that betrays it.
    ok, text = judge(CORE / "models/reuse.vigil", HERE / "traces/reuse.trace")
    assert ok and count(text, "a run of the scenario") == 21, text
    assert "After 4 of 6 marks the recording has mismatched(1, 2). The model can only give reply(1, 2)" in text
    assert "After 4 of 5 marks the recording has unanswered(1, 3). The model can only give reply(1, 3)" in text
    found = runs_of_the_scenario(CORE / "models/reuse.vigil", (HERE / "traces/reuse_rattle.trace").read_text())
    assert [is_run for _, is_run, _ in found] == [True] * 4

    # Framing: every cut of every server, and none of the swapped controls.
    sees = "sent, handled, answered, left_over, rejected, unanswered"
    for name, cuts, controls in [("framing", 336, 3), ("framing_c17", 112, 1)]:
        found = runs_of_the_scenario(CORE / "models/framing.vigil", observing(HERE / f"traces/{name}.trace", sees))
        assert sum(is_run for title, is_run, _ in found if "control" not in title) == cuts, name
        assert sum("control" in title and not is_run for title, is_run, _ in found) == controls, name
        assert len(found) == cuts + controls

    # #419. Each host declares its contract before replay. A joining
    # listener cannot report stopped before a cancelled handler notices.
    model = CORE / "models/shutdown.vigil"
    for server, scenario in {"c17": 2, "blood": 5, "rattle": 3, "csharp": 4}.items():
        trace = (HERE / f"traces/shutdown_{server}.trace").read_text()
        header = f"  from scenario {scenario} seed 0"
        assert trace.count(header) == 10 and "stamped within" not in trace, server
        found = runs_of_the_scenario(model, trace)
        assert len(found) == 10, server
        assert [ok for title, ok, _ in found if title.startswith("stop")] == [True] * 5, server
        assert [ok for title, ok, _ in found if title.startswith("control")] == [False] * 5, server

        if server == "blood":
            # A late poll can follow EOF. It cannot replace a handler notice.
            late = re.sub(r"  watch_cut\(2\) (\d+)\n  told\(2\) (\d+)", r"  told(2) \1\n  watch_cut(2) \2", trace)
            assert late != trace and judge_text(model, late)[0]
            ok, why = judge_text(model, late.replace("watch_cut", "cut"))
            assert not ok and "has told(2). The model can only give cut(2)" in why, why

        # Keep the original stricter rule as a control. No change to clocks.
        if server in ("rattle", "csharp"):
            strict = trace.replace(header, "  from scenario 2 seed 0")
            matched = runs_of_the_scenario(model, strict)
            expected = 3 if server == "rattle" else 0
            assert len(matched) == 10 and sum(ok for _, ok, _ in matched) == expected, server
            for title, ok, why in matched:
                if title.startswith("stop") and not ok:
                    assert "has told(2). The model can only give cut(2)" in why, (server, why)
            # The old sensitivity experiment allowed a hypothetical 1 ms stamp delay.
            fuzzy = strict.replace("  observes ", "  stamped within 1ms\n  observes ")
            delayed = runs_of_the_scenario(model, fuzzy)
            assert len(delayed) == 10 and sum(ok for _, ok, _ in delayed) == (5 if server == "rattle" else 0)
            assert not any(ok for title, ok, _ in delayed if title.startswith("control")), server
        if server == "csharp":
            joining = trace.replace(header, "  from scenario 3 seed 0")
            rejected = runs_of_the_scenario(model, joining)
            assert len(rejected) == 10 and all(not ok for _, ok, _ in rejected)
            assert all("has stopped. The model can only give cut(2)" in why for _, _, why in rejected)


def response_credit():
    """A pending reply owns its upload credit even after cancellation."""
    model = HERE / "response_credit.vigil"
    ok, text = judge(model, HERE / "traces/response_credit.trace")
    assert ok, text
    assert "not judged" not in text
    assert count(text, "every property holds") == 4
    assert count(text, "(as recorded)") == 2
    for build in ["stock", "step"]:
        for schedule in ["complete", "cancel"]:
            assert f"{build}, {schedule}: every property holds" in text
    assert "early, complete: violates held_for_write (as recorded)" in text
    assert "early, cancel: violates cancel_holds, held_for_write (as recorded)" in text
    # The free count looks right again at the end. The observations during
    # cancellation expose the early return of credit.
    ok, text = judge_text(model, 'trace "early on cancellation"\n  from scenario 2 seed 0\n  reading(1) 0\n  writing(1) 1\n  cancelled(4) 2\n  during(200) 3\n  settling(4) 4\n  terminal(0) 5\n  returned(4) 6\n  after(200) 7\n')
    assert not ok and "violates cancel_holds, held_for_write" in text
    # Every other mark agrees with a valid completion.
    ok, text = judge_text(model, 'trace "before settlement"\n  from scenario 1 seed 0\n  reading(1) 0\n  writing(1) 1\n  during(503) 2\n  settling(4) 3\n  terminal(1) 4\n  returned(4) 5\n  after(200) 6\n')
    assert not ok and "violates held_for_write" in text


def idle_retry():
    """A successful retry can still hold a full receive window."""
    model = HERE / "idle_retry.vigil"
    for name in ["idle_retry", "idle_retry_reload", "idle_retry_common"]:
        path = HERE / f"traces/{name}.trace"
        trace = path.read_text()
        assert count(trace, "pending(8192)") == 3 and count(trace, "pending(0)") == 3, name
        ok, text = judge(model, path)
        assert ok, text
        assert "not judged" not in text
        assert count(text, "every property holds") == 3
        assert count(text, "(as recorded)") == 3
        for schedule in ["reuse", "eof", "stop"]:
            assert f"stock, {schedule}: violates empty_wait (as recorded)" in text
            assert f"retry, {schedule}: every property holds" in text
    # The destination is empty, but the next request went unanswered.
    ok, text = judge_text(model, 'trace "lost GET"\n  from scenario 1 seed 0\n  parked(0) 1\n  report(1) 2\n  pending(0) 3\n  outcome(0) 4\n')
    assert not ok and "violates peer_result" in text


def idle_race():
    """A rescued HTTP 200 is not evidence of unaided progress, and the idle
    reader must remember queued data and release storage independently."""
    model = HERE / "idle_race.vigil"
    path = HERE / "traces/idle_race.trace"
    trace = path.read_text()
    assert count(trace, "queued(27)") == 16 and count(trace, "outcome(200)") == 16
    assert count(trace, "stranded(27)") == 8 and count(trace, "rescue(1)") == 8
    ok, text = judge(model, path)
    assert ok, text
    assert "not judged" not in text
    assert count(text, "every property holds") == 8
    assert count(text, "violates unaided (as recorded)") == 8
    # A successful reply without the barrier observation proves nothing about
    # this schedule, even if the driver recorded no intervention.
    ok, text = judge_text(model, 'trace "missing barrier"\n  from scenario 1 seed 0\n  parked(0) 1\n  report(1) 2\n  outcome(200) 3\n  answered(1) 4\n')
    assert not ok and "violates order" in text
    ok, text = judge_text(model, 'trace "late"\n  from scenario 1 seed 0\n  parked(0) 1\n  report(1) 2\n  queued(27) 3\n  outcome(200) 10000000000\n  answered(1) 10000000001\n')
    assert not ok and "violates observed" in text
    ok, text = judge_text(model, 'trace "reversed"\n  from scenario 2 seed 0\n  expect violates unaided\n  parked(0) 1\n  report(1) 2\n  queued(27) 3\n  outcome(200) 4\n  stranded(27) 5\n  rescue(1) 6\n  answered(1) 7\n')
    assert not ok and "violates completion" in text

    ok, text = vigil("check", model)
    assert ok, text
    assert count(text, "proved by induction, for input of every length: 13 states, each under 5 inputs") == 2
    ok, text = vigil("mutants", model)
    assert ok, text
    assert 'caught by   proof parked_data_has_an_edge: after input "report", "miss", "arrive", "report", "rearm"' in text
    assert 'caught by   proof parked_destination_is_empty: after input "report", "miss", "rearm"' in text


def drain_window():
    """Each C# drain lease is returned once after its last read settles."""
    model = HERE / "drain_window.vigil"
    path = HERE / "traces/drain_window.trace"
    ok, text = judge(model, path, "ms")
    assert ok and count(text, "every property holds") == 32, text
    for build in ("stock", "small"):
        for transport in ("watched", "portable"):
            for outcome, sizes in (("EOF", (0, 255, 256, 257, 8193, 16385)), ("abort", (0, 257))):
                for size in sizes:
                    assert f"   {build} {transport} {size} {outcome}: every property holds" in text
    # Keep the counts and order, change only the reader on the last mark.
    ok, text = judge_text(model, 'trace "different reader"\n  from scenario 1 seed 0\n  rent(1) 0\n  eof(1) 1\n  freed(2) 2\n')
    assert not ok and "violates reader" in text, text
    # A balanced final count still allows an overlap or an early release.
    for scenario, events, rule in (
        (3, "first positive rent returned eof freed", "separate"),
        (2, "rent freed cancelled", "ownership"),
        (1, "rent eof", "released"),
    ):
        marks = "".join(f"  {mark}(1) {i}\n" for i, mark in enumerate(events.split()))
        ok, text = judge_text(model, f'trace "wrong"\n  from scenario {scenario} seed 0\n' + marks)
        assert not ok and f"violates {rule}" in text, text


def park():
    """All 48 cohorts waited for the observed parked count before warmup."""
    model = HERE / "park.vigil"
    ok, text = judge(model, HERE / "traces/park.trace", "ms")
    assert ok and count(text, "every property holds") == 48, text
    for arm in ("watch", "net", "watchSteps", "netSteps"):
        for batch in range(1, 5):
            for group in range(1, 4):
                assert f"   {arm} batch {batch} group {group}: every property holds" in text
    for scenario, events, rule in (
        (1, "dialed warm parked checked", "order"),
        (1, "dialed parked checked", "once"),
        (1, "dialed dialed parked warm checked", "once"),
        (1, "dialed short warm checked", "size"),
        (2, "dialed accepted admitted empty opened parked warm checked", "steps"),
    ):
        marks = "".join(f"  {mark}(1000) {i}\n" for i, mark in enumerate(events.split()))
        marks = marks.replace("short(1000)", "parked(999)")
        ok, text = judge_text(model, f'trace "wrong"\n  from scenario {scenario} seed 0\n' + marks)
        assert not ok and f"violates {rule}" in text, text


def upload_idle():
    """Eight upload restarts waited for three full-credit observations."""
    import json
    import runpy

    folder = HERE.parents[1] / "bench/deployment/footprint/credit/idle"
    render = runpy.run_path(str(folder / "orders.py"))["render"]
    model = HERE / "upload_idle.vigil"
    for filename in ("trials.jsonl", "pool.jsonl"):
        with (folder / filename).open() as source:
            next(source)
            rows = list(map(json.loads, source))
        assert len(rows) == 4
        ok, text = judge_text(model, render(rows))
        assert ok and count(text, "every property holds") == 4, text

    full = 128 << 20
    names = ("drained", "first", "middle", "last", "resumed", "occupied", "recovered")
    ticks = (0, 1, 5, 15, 15, 16, 17)
    exact = [[name, 0 if name == "occupied" else full, t * 10**9] for name, t in zip(names, ticks)]
    trace = render([dict(idle=exact)])
    ok, text = judge_text(model, trace)
    assert ok and "every property holds" in text, text
    for mark, value, ns in exact[1:5]:
        on_time = f"{mark}({value}) {ns}"
        early = trace.replace(on_time, f"{mark}({value}) {ns - 1}")
        ok, text = judge_text(model, early)
        rule = "restart" if mark == "resumed" else "samples"
        assert not ok and f"violates {rule}" in text, text
    for mark, value, ns in exact:
        altered = trace.replace(f"{mark}({value}) {ns}", f"{mark}({value + 1}) {ns}")
        ok, text = judge_text(model, altered)
        assert not ok and "violates" in text, text


def body_credit():
    """Eight concurrent uploads exhaust the budget and return it in all 128 waves."""
    import json
    import runpy
    from copy import deepcopy

    folder = HERE.parents[1] / "bench/deployment/footprint/credit"
    render = runpy.run_path(str(folder / "orders.py"))["render"]
    model = HERE / "body_credit.vigil"
    for filename in ("trials.jsonl", "lifetime.jsonl"):
        with (folder / filename).open() as source:
            next(source)
            groups = [g for row in map(json.loads, source) for g in row["waves"]]
        assert len(groups) == 64
        ok, text = judge_text(model, render(groups))
        assert ok and count(text, "every property holds") == 64, text

    for size in (1 << 20, 16 << 20):
        sample = next(g for g in groups if g["size"] == size)
        for index, item, rule in ((8, -1, "charge"), (9, -1, "occupied"), (10, 1, "refusal"),
                                  (11, 1, "occupied"), (12, 1, "replies"), (13, -1, "budget")):
            altered = deepcopy(sample)
            altered["marks"][index][item] += 1
            ok, text = judge_text(model, render([altered]))
            assert not ok and f"violates {rule}" in text, text
        late = deepcopy(sample)
        late["marks"].append(late["marks"].pop(10))
        ok, text = judge_text(model, render([late]))
        assert not ok and "violates order" in text, text


def native_listeners():
    """All three adapters separate listener totals from request failures."""
    model = HERE / "native_listeners.vigil"
    trace = (HERE / "traces/native_listeners.trace").read_text()
    languages = (".NET 11", "Blood", "Native Rattle")
    for language in languages:
        assert trace.count(f'trace "{language} listener results"') == 1
    ok, text = judge_text(model, trace, "ms")
    assert ok and count(text, "every property holds") == len(languages), text
    for old, new, rule in [
        ("bind_error(0, 0, 1, 0)", "bind_error(0, 0, 0, 0)", "startup"),
        ("drain(1, 0, 0, 1)", "drain(1, 0, 1, 1)", "separate"),
        ("expired(0, 1, 0, 1)", "expired(0, 2, 0, 1)", "joined"),
    ]:
        assert trace.count(old) == len(languages), old
        ok, text = judge_text(model, trace.replace(old, new), "ms")
        assert not ok and count(text, f"violates {rule}") == len(languages), text


def origin_restart():
    """RC8 serves the first POST despite a bind failure and never repeats the interrupted second POST."""
    model = HERE / "origin_restart.vigil"
    trace = HERE / "traces/origin_restart.trace"
    ok, text = judge(model, trace, "ms")
    assert ok and count(text, "every property holds") == 1 and "a run of the scenario" in text, text

    # Keep the client-visible failure before the rebind. A fresh success
    # cannot replace that outcome or prove an interrupted POST had no effect.
    recorded = trace.read_text()
    for before, after, rule in [
        ("completed(1)", "failed(1)", "incumbent"),
        ("failed(2) 5\n  rebound 6", "rebound 5\n  failed(2) 6", "restart"),
        ("completed(3)", "completed(2)", "no_retry"),
    ]:
        assert recorded.count(before) == 1, before
        ok, text = judge_text(model, recorded.replace(before, after), "ms")
        failures = text.splitlines()[0].partition("violates ")[2].split(", ")
        assert not ok and {"conformance", rule} <= set(failures), text


def supervisor_takeover():
    """The RC10 standby takes over after primary loss and waits for both old workers."""
    model = HERE / "supervisor_takeover.vigil"
    trace = HERE.parents[1] / "evidence/server_build/b9923a21/rollout/takeover.trace"
    recorded = trace.read_text()
    ok, text = judge_text(model, recorded, "ms")
    assert ok and count(text, "every property holds") == 1 and "exactly these 9 marks" in text, text
    for before, after, rule in [
        ("lost 3\n  takeover 4", "takeover 3\n  lost 4", "loss"),
        ("exited 7\n  stopped 8", "stopped 7\n  exited 8", "barrier"),
    ]:
        assert recorded.count(before) == 1, before
        ok, text = judge_text(model, recorded.replace(before, after), "ms")
        failures = text.splitlines()[0].partition("violates ")[2].split(", ")
        assert not ok and {"conformance", rule} <= set(failures), text


def origin_service():
    """The origin outlives its helper and the wrapper waits for child exit."""
    model = HERE / "origin_service.vigil"
    # Synthetic order controls. Use scripts/origin/live.py for actual observations.
    marks = "ready helper_exit served stop closed exited stopped".split()

    def check(order):
        trace = ('trace "service control"\n  from scenario 1 seed 0\n  observes '
                 + ", ".join(marks) + "\n  expect holds\n"
                 + "".join(f"  {name} {i}\n" for i, name in enumerate(order)))
        return judge_text(model, trace, "ms")

    ok, text = check(marks)
    assert ok and "every property holds" in text and "exactly these 7 marks" in text, text
    for i, rule in enumerate(("available", "available", "available", "drain", "drain", "joined")):
        swapped = marks.copy()
        swapped[i], swapped[i + 1] = swapped[i + 1], swapped[i]
        ok, text = check(swapped)
        failures = text.splitlines()[0].partition("violates ")[2].split(" (")[0].split(", ")
        assert not ok and {"conformance", rule} <= set(failures), text


def _switch_orders(model, marks, scenarios, rules):
    """Reject a replayed reload and every adjacent swap in each synthetic order."""
    def check(order):
        traces = "".join(f'trace "reload control {scenario}"\n  from scenario {scenario} seed 0\n  observes '
                         + ", ".join(marks) + "\n  expect holds\n"
                         + "".join(f"  {name} {i}\n" for i, name in enumerate(order))
                         for scenario in scenarios)
        return judge_text(HERE / model, traces, "ms")

    ok, text = check(marks)
    assert ok and count(text, "every property holds") == len(scenarios), text
    assert count(text, f"exactly these {len(marks)} marks") == len(scenarios), text

    def reject(order, rule):
        ok, text = check(order)
        assert not ok and count(text, "violates") == len(scenarios), text
        for line in text.splitlines():
            if "violates" in line:
                failures = line.partition("violates ")[2].split(" (")[0].split(", ")
                assert {"conformance", rule} <= set(failures), text

    after_exit = marks.index("helper_exit") + 1
    reject(marks[:after_exit] + ["reload"] + marks[after_exit:], "single")
    assert len(rules) == len(marks) - 1
    for i, rule in enumerate(rules):
        swapped = marks.copy()
        swapped[i], swapped[i + 1] = swapped[i + 1], swapped[i]
        reject(swapped, rule)


def service_reload():
    """With or without a helper acknowledgement, wait for both old workers."""
    # The same eight marks cannot distinguish acknowledgements. The driver
    # must check helper status and reply separately.
    marks = "held reload helper_exit first fresh released exited stopped".split()
    rules = "single handoff handoff service service barrier barrier".split()
    _switch_orders("service_reload.vigil", marks, (1, 2), rules)


def service_queue():
    """The full rollback listener outlives the helper and serves all queued GETs."""
    marks = "held full queued reload helper_exit first retained vacancy answered empty fresh released exited stopped".split()
    rules = "fill fill fill handoff handoff preserve preserve drain drain drain service barrier barrier".split()
    _switch_orders("service_queue.vigil", marks, (1,), rules)


def early_takeover():
    """Both switches lose the primary before discovering the first clean worker exit."""
    model = HERE / "early_takeover.vigil"
    trace = HERE.parents[1] / "evidence/server_build/b9923a21/rollout/early.trace"
    recorded = trace.read_text()
    ok, text = judge_text(model, recorded, "ms")
    assert ok and count(text, "every property holds") == count(text, "exactly these 9 marks") == 2, text
    for direction in ("promotion", "rollback"):
        assert recorded.count(f'trace "{direction} without acknowledgement"') == 1, direction
    for before, after, rule in [
        ("lost 2\n  first 3", "first 2\n  lost 3", "loss"),
        ("first 3\n  takeover 4", "takeover 3\n  first 4", "handoff"),
        ("exited 7\n  stopped 8", "stopped 7\n  exited 8", "barrier"),
    ]:
        assert recorded.count(before) == 2, before
        ok, text = judge_text(model, recorded.replace(before, after), "ms")
        assert not ok and count(text, "violates") == 2, text
        for line in text.splitlines():
            if "violates" in line:
                failures = line.partition("violates ")[2].split(" (")[0].split(", ")
                assert {"conformance", rule} <= set(failures), text


def download_takeover():
    """Both switches keep the same download pending through takeover and check EOF before stop."""
    model = HERE / "download_takeover.vigil"
    trace = HERE.parents[1] / "evidence/server_build/b9923a21/rollout/download.trace"
    recorded = trace.read_text()
    ok, text = judge_text(model, recorded, "ms")
    assert ok and count(text, "every property holds") == count(text, "exactly these 12 marks") == 2, text
    for direction in ("promotion", "rollback"):
        assert recorded.count(f'trace "{direction} download"') == 1, direction
    for before, after, rule in [
        ("pending 3\n  lost 4", "lost 3\n  pending 4", "pressure"),
        ("takeover 5\n  pending_after 6", "pending_after 5\n  takeover 6", "retained"),
        ("released 8\n  complete 9", "complete 8\n  released 9", "drain"),
        ("complete 9\n  exited 10", "exited 9\n  complete 10", "drain"),
        ("exited 10\n  stopped 11", "stopped 10\n  exited 11", "barrier"),
    ]:
        assert recorded.count(before) == 2, before
        ok, text = judge_text(model, recorded.replace(before, after), "ms")
        assert not ok and count(text, "violates") == 2, text
        for line in text.splitlines():
            if "violates" in line:
                failures = line.partition("violates ")[2].split(" (")[0].split(", ")
                assert {"conformance", rule} <= set(failures), text


def proxy_queue():
    """Both switches preserve queued proxy clients before the replacement workers resume."""
    model = HERE / "proxy_queue.vigil"
    trace = HERE.parents[1] / "evidence/server_build/b9923a21/rollout/proxy_queue.trace"
    recorded = trace.read_text()
    ok, text = judge_text(model, recorded, "ms")
    assert ok and count(text, "every property holds") == count(text, "exactly these 14 marks") == 2, text
    for before, after, rule in [
        ("queued 4\n  lost 5", "lost 4\n  queued 5", "handoff"),
        ("preserved 7\n  resumed 8", "resumed 7\n  preserved 8", "resume"),
        ("answered 9\n  fresh 10", "fresh 9\n  answered 10", "service"),
    ]:
        assert recorded.count(before) == 2, before
        ok, text = judge_text(model, recorded.replace(before, after), "ms")
        assert not ok and count(text, f"violates conformance, {rule}") == 2, text


def listener_outcomes():
    """A failed handler can drain and a completed drain can still fail cleanup."""
    model = HERE / "listener_outcomes.vigil"
    trace = (HERE / "traces/listener_outcomes.trace").read_text()
    ok, text = judge_text(model, trace, "ms")
    assert ok and "every property holds" in text, text
    for old, new, rule in [
        ("handler(1, 1, 2, 1)", "handler(1, 1, 3, 1)", "separate"),
        ("handover(2, 1, 2, 1)", "handover(3, 1, 2, 1)", "outer"),
        ("cleanup(3, 1, 3, 1)", "cleanup(4, 1, 2, 1)", "disposed"),
    ]:
        assert trace.count(old) == 1, old
        ok, text = judge_text(model, trace.replace(old, new), "ms")
        assert not ok and f"violates {rule}" in text, text


def generation_credit():
    """Sixteen expired C# listeners keep their charges until handler exit."""
    model = HERE / "generation_credit.vigil"
    trace = (HERE / "traces/generation_credit.trace").read_text()
    ok, text = judge_text(model, trace, "ms")
    assert ok and "every property holds" in text, text

    # A recovered final balance hides an early refund or an admission
    # against the wrong budget in a single intermediate generation.
    for old, new, rule in [
        ("expired(8, 8, 8, 0)", "expired(8, 8, 8, 65536)", "expiry"),
        ("refused(8, 503, 0)", "refused(8, 100, 0)", "refusal"),
        ("recovered(8, 524288)", "recovered(8, 458752)", "refund"),
    ]:
        assert trace.count(old) == 1, old
        ok, text = judge_text(model, trace.replace(old, new), "ms")
        assert not ok and f"violates {rule}" in text, text


def stop_race():
    """Requests that collide with a stop get one outcome, and the right one."""
    model = HERE / "stop_race.vigil"
    for server in ("c17", "blood", "csharp", "rattle"):
        trace = (HERE / f"traces/stop_race_{server}.trace").read_text()
        ok, text = judge_text(model, trace)
        assert ok and count(text, "every property holds") == 5, text
        # Both sides won some of each race, or it says nothing.
        assert trace.count(" answered(") > 50 and trace.count(" told(") > 50
    # The same run with one reply lost, and with one client forgotten.
    first = re.search(r" answered\((\d+)\)", trace)
    who = first.group(1)
    for old, new, rule in [
        (f" answered({who})", f" told({who})", "fair_race"),
        (f" answered({who})", " a_line_to_drop", "every_start_is_answered"),
    ]:
        altered = trace.replace(old, new, 1)
        altered = re.sub(r"\n  a_line_to_drop \d+", "", altered)
        ok, text = judge_text(model, altered)
        assert not ok and rule in text, text


def stop_cut():
    """Nobody is cut off before the grace period is over, by a nanosecond."""
    model = HERE / "stop_cut.vigil"
    for server in ("c17", "blood", "csharp", "rattle"):
        trace = (HERE / f"traces/stop_cut_{server}.trace").read_text()
        ok, text = judge_text(model, trace)
        assert ok and count(text, "every property holds") == 5, text
        assert trace.count(" answered(") > 50 and trace.count(" told(") > 50
    # Move the first cut of the first stop to the end of the period, and then just before it.
    first = trace.index("\ntrace ")
    second = trace.index("\ntrace ", first + 1)
    began = int(re.search(r"stop_began (\d+)", trace)[1])
    lines = trace[first:second].strip("\n").split("\n")
    at = next(i for i, line in enumerate(lines) if " told(" in line)
    who = re.search(r"told\((\d+)\)", lines[at])[1]
    over = began + 150_000_000
    for when, holds in ((over, True), (over - 1, False)):
        marks = [line for i, line in enumerate(lines[2:], 2) if i != at and f"expired({who})" not in line]
        marks.append(f"  told({who}) {when}")
        marks.sort(key=lambda line: int(line.split()[1]))
        ok, text = judge_text(model, "\n".join(lines[:2] + marks) + "\n")
        assert ok == holds and (holds or "violates whole_grace" in text), text


def dial_release():
    """Every warmup waits for both the dial-start target and permission."""
    import json
    import runpy

    folder = HERE.parents[1] / "bench/deployment/footprint/board/park/backlog/release"
    render = runpy.run_path(str(folder / "orders.py"))["render"]
    model = HERE / "dial_release.vigil"
    with (folder / "trials.jsonl").open() as source:
        next(source)  # artifact hashes
        groups = [g for row in map(json.loads, source) for g in row["cycles"]]
    assert len(groups) == 54 and all(len(g["dials"]) == 1000 for g in groups)
    ok, text = judge_text(model, render(groups))
    assert ok and count(text, "every property holds") == 54, text

    target = 3_000_000_000

    def trial(dial, permit, release):
        return render([dict(dial_ns=dial, permit_ns=permit, released_ns=release, dials=[None] * 1000)])

    for gap in (-1, 0, 1):
        permit = target + gap
        ok, text = judge_text(model, trial(1, permit, max(target, permit)))
        assert ok and "every property holds" in text, text
    late = trial(1, target, target + 7)
    assert "release(1000) 3000000007" in late
    for trace, rule in (
        (trial(1, 2, target - 1), "after_target"),
        (trial(1, target + 1, target), "after_permit"),
        (trial(2, 1, target), "connected_first"),
        (late.replace("release(1000)", "release(999)"), "cohort"),
        (late.replace("target(1000) 3000000000", "target(1000) 2999999999"), "fixed"),
    ):
        ok, text = judge_text(model, trace)
        assert not ok and f"violates {rule}" in text, text


def continue_order():
    """Six programs answer 138 waiting uploads and 150 controls in order."""
    from itertools import permutations

    model = HERE / "continue_order.vigil"
    archive = HERE / "continue" / "runs.trace"
    # Independently enumerate the wire sizes and cuts. The scenario belongs
    # to the request. A missing grant must never turn into a no-Expect run.
    expected = []
    for language in ("csharp", "blood", "rattle"):
        for app in ("fixture", "hello"):
            for encoding, size in (("fixed", 3), ("chunked", 18)):
                name = f"{language} {app} {encoding}"
                expected.append((f"{name} single write", 2))
                for wait in (False, True):
                    expected.extend((f"{name} expect={wait} cut={i}", 1 if wait else 2)
                                    for i in range(size + 1))

    blocks = archive.read_text().removeprefix('trace "').split('\ntrace "')
    for block, (name, scenario) in zip(blocks, expected, strict=True):
        label, source, outcome, *events = block.splitlines()
        assert (label, source, outcome) == (name + '"', f"  from scenario {scenario} seed 0", "  expect holds")
        # Vigil groups equal timestamps. Keep a separate tick for each action.
        assert len(events) == (4 if scenario == 1 else 3)
        assert all(event.endswith(f" {i}") for i, event in enumerate(events)), name
    ok, text = judge(model, archive, "ms")
    assert ok and count(text, "every property holds") == 288, text

    # Challenge the order independently of the recorder. Each scenario
    # admits only one permutation across zero, one or two grants.
    trials = []
    valid = []
    for scenario, allowed in ((1, "head grant body echo"), (2, "head body echo")):
        for grants in range(3):
            marks = ["head", "body", "echo"] + ["grant"] * grants
            for events in sorted(set(permutations(marks))):
                name = f"order {len(valid)}"
                valid.append(" ".join(events) == allowed)
                trials.extend([f'trace "{name}"', f"  from scenario {scenario} seed 0"])
                trials.extend(f"  {event}(1) {i}" for i, event in enumerate(events))
    ok, text = judge_text(model, "\n".join(trials) + "\n")
    assert not ok and len(valid) == 180 and sum(valid) == 2
    for i, accepted in enumerate(valid):
        result = f"ok   order {i}: every property holds" if accepted else f"FAIL order {i}: violates"
        assert result in text, result


WRITER_EVENTS = {"queued", "independent", "pending", "resume", "whole", "successor",
                 "expire", "prefix", "eof", "recovered", "stopped"}
PRODUCER_EVENTS = {"queued", "stop", "failed(1)", "failed(2)", "refused(1)", "refused(2)",
                   "timeout", "cancelled", "entered", "release", "completed", "drained", "expired"}


def judge_events(model, rows, modes, allowed, *, first_scenario=1):
    # Give each observation a distinct ordinal. Timing bounds are checked
    # separately against the recorded clocks, never against these ticks.
    lines = []
    for scenario, (mode, row) in enumerate(zip(modes, rows, strict=True), first_scenario):
        if (row.get("mode") != mode or not isinstance(row.get("events"), list) or
                any(not isinstance(event, str) or event not in allowed for event in row["events"])):
            raise ValueError("unknown mode or event")
        lines.extend([f'trace "{mode}"', f"  from scenario {scenario} seed 0", "  expect holds"])
        lines.extend(f"  {event} {i}" for i, event in enumerate(row["events"]))
    ok, text = judge_text(HERE / model, "\n".join(lines) + "\n", "ms")
    if not ok or "not judged" in text or any(
            text.count(f"ok   {mode}: every property holds") != 1 for mode in modes):
        raise ValueError(text)


def judge_writer(rows):
    judge_events("writer_pressure.vigil", rows, ("resume", "expire"), WRITER_EVENTS)


def judge_producer(rows, *, independent_metrics=False):
    modes = ("timeout", "cancel")
    for mode, row in zip(modes, rows, strict=True):
        for key, minimum in (("queued_bytes", 1), ("prefix_bytes", 8)):
            pair = row.get(key)
            if not isinstance(pair, list) or len(pair) != 2 or any(type(n) is not int or n < minimum for n in pair):
                raise ValueError(f"invalid {key}")
        first, last = row.get("first_ms"), row.get("last_ms")
        low, high = (1950, 2700) if mode == "timeout" else (250, 1300)
        if type(first) not in (int, float) or type(last) not in (int, float) or not low <= first <= last <= high:
            raise ValueError(f"invalid {mode} window")
        if mode == "timeout":
            recovery = row.get("recovery_ms")
            if type(recovery) not in (int, float) or not 0 <= recovery <= 1000:
                raise ValueError("invalid recovery time")
        elif "recovery_ms" in row:
            raise ValueError("unexpected recovery after cancellation")
    # Scenarios 6 and 7 allow sampled counts to precede the producer's
    # continuation. Keep the observed order and the native scenarios intact.
    judge_events("producer_exit.vigil", rows, modes, PRODUCER_EVENTS,
                 first_scenario=6 if independent_metrics else 1)


def producer_exit():
    """Two blocked producers exit on timeout or cancellation in three native hosts."""
    records = (HERE / "traces/producer_exit.jsonl").read_text().splitlines()
    for server, line in zip(("Blood", "Rattle", "Rattle buffered"), records, strict=True):
        row = json.loads(line)
        if row.get("server") != server or not isinstance(row.get("observations"), list):
            raise ValueError(f"expected {server} observations")
        judge_producer(row["observations"])


def writer_pressure():
    """Three listeners recover after a completed and an expired response."""
    records = (HERE / "traces/writer_pressure.jsonl").read_text().splitlines()
    for server, line in zip(("Blood", "Rattle", "C#"), records, strict=True):
        row = json.loads(line)
        assert row["server"] == server
        complete, expired = row["observations"]
        assert complete["bytes"] == 16 << 20 and 0 < expired["bytes"] < complete["bytes"]
        assert expired["open_from_send_ms"] >= 1950 and expired["fin_from_head_ms"] <= 2700
        for observation in (complete, expired):
            assert min(observation["before"], observation["after"]) > 0
            for key in ("independent_ms", "recovery_ms"):
                assert 0 <= observation[key] <= 1000
        judge_writer(row["observations"])


def judge_mixed(result):
    modes = {"C#": ["mixed"], "Blood": ["blocked", "mixed"], "Rattle": ["blocked", "mixed"]}
    builds = result["builds"]
    if len(builds) != (2 if result["server"] == "C#" else 1) or any(
            len(value) != 64 or set(value) - set("0123456789abcdef") for value in builds.values()):
        raise ValueError("missing build identity")
    for mode, row in zip(modes[result["server"]], result["observations"], strict=True):
        for key in ("queued", "pending"):
            pair = row[key]
            if len(pair) != 2 or any(type(n) is not int or n <= 0 for n in pair):
                raise ValueError(f"missing pressure at {key}")
        if row["mode"] != mode:
            raise ValueError("wrong mixed upload control")
        if mode == "blocked":
            if row["blocked_ns"] < 10**9 or row["events"] != ["queued", "queued"]:
                raise ValueError("unconfirmed worker stall")
            continue
        for key in ("upload_ns", "recovery_ns"):
            if not 0 < row[key] <= 10**9:
                raise ValueError(f"{key} missed one second")
        if min(row["held_pss_kib"], row["after_pss_kib"], row["cpu_ns"]) <= 0:
            raise ValueError("missing resource observation")
        allowed = {"queued", "continued", "refused", "completed", "reused", "stillQueued", "resumed", "recovered"}
        judge_events("mixed_replies.vigil", [row], ["mixed"], allowed)


def mixed_replies():
    """Two queued downloads leave upload credit usable on each native host."""
    path = HERE.parents[1] / "tests/server/writer_pressure/mixed/results.jsonl"
    for server, line in zip(("Blood", "Rattle", "C#"), path.read_text().splitlines(), strict=True):
        result = json.loads(line)
        assert result["server"] == server
        judge_mixed(result)
        # A competing 100 instead of 503 must invalidate the recorded order.
        events = result["observations"][-1]["events"]
        events[events.index("refused")] = "continued"
        try:
            judge_mixed(result)
        except ValueError as error:
            if "violates admission" not in str(error):
                raise
        else:
            raise ValueError(f"{server} admitted two full uploads")


def judge_mixed_stop(rows):
    if len(rows) != 17:
        raise ValueError("expected sixteen expired generations and a final drain")
    marks = []
    build = rows[0]["builds"]
    for i, row in enumerate(rows, 1):
        if row["generation"] != i or row["builds"] != build or not build:
            raise ValueError("generation order or binary changed")
        if not 0 < row["fetch_ns"] <= 10**9 or not 0 < row["stop_ns"] <= 2 * 10**9:
            raise ValueError(f"generation {i} exceeded admission or stop window")
        marks.append(f"ready({i},{row['ready']})")
        if i == 17:
            if (row["status"], row["credit"], row["outcomes"]) != ("Drained", 4, [2, 0, 0, 2]):
                raise ValueError("replacement did not drain")
            marks.append(f"drained({row['returned']})")
            continue
        if row["status"] != "TimedOut" or row["stop_ns"] < 10**9:
            raise ValueError("missed grace period")
        if len(row["queued"]) != 2 or min(row["queued"]) <= 0:
            raise ValueError("missing queued output")
        if len(row["prefix"]) != 2 or any(not 8 <= n < 128 * 65545 for n in row["prefix"]):
            raise ValueError("expected two incomplete responses")
        if min(row["cpu_ns"], row["before_kib"], row["after_kib"]) <= 0:
            raise ValueError("missing resource measurements")
        complete, cancelled, refused, total = row["outcomes"]
        if (complete, refused, total) != (1, 1, 5):
            raise ValueError("unexpected exchange totals")
        marks.extend([f"held({i},{row['credit']},{len(row['queued'])})",
                      f"expired({i},{row['returned']},{cancelled})",
                      f"retired({i},{row['survivors']})"])
    trace = ['trace "mixed stop"', '  from scenario 1 seed 0', '  expect holds']
    trace.extend(f"  {mark} {i}" for i, mark in enumerate(marks))
    ok, text = judge_text(HERE / "mixed_stop.vigil", "\n".join(trace) + "\n", "ms")
    if not ok or "mixed stop: every property holds" not in text:
        raise ValueError(text)


def mixed_stop():
    """Three hosts return all upload credit and release the original sockets across sixteen forced stops."""
    path = HERE.parents[1] / "tests/server/writer_pressure/mixed/stop.jsonl"
    # The pre-fix .NET build completed all credit and socket checks but
    # reported two expirations early. Do not relax the original minimum.
    original = [json.loads(line) for line in path.with_name("early.jsonl").read_text().splitlines()]
    try:
        judge_mixed_stop(original)
    except ValueError as error:
        if str(error) != "missed grace period":
            raise
    else:
        raise ValueError("lost the early-stop counterexample")
    records = [json.loads(line) for line in path.read_text().splitlines()]
    assert len(records) == 51
    for name in ("Blood", "Rattle", "C#"):
        rows = [r for r in records if r["server"] == name]
        judge_mixed_stop(rows)
        for key, value, reason in (("returned", 0, "refund"), ("survivors", 1, "release"),
                                   ("credit", 4, "pressure"), ("stop_ns", 2000000001, "window")):
            altered = rows.copy()
            altered[7] = dict(rows[7], **{key: value})
            try:
                judge_mixed_stop(altered)
            except ValueError as error:
                if reason not in str(error):
                    raise
            else:
                raise ValueError(f"unnoticed {key} change")


def writer_reuse():
    """Four trials per native Rattle recording missed progress even though all connections recovered."""
    # The live report fails for any missed progress. The historical check
    # must preserve the four counterexamples and reject corrupted traces.
    subprocess.run([sys.executable, "-B", "-m", "unittest", "bench.rattle.writer_reuse.test_report",
                    "bench.rattle.writer_reuse.test_budget"],
                   cwd=HERE.parents[1], check=True, timeout=60)


def occupancy_memory():
    """All 64 refills returned to baseline without a surviving paused socket."""
    root = HERE.parents[1]
    model = HERE / "occupancy_memory.vigil"
    with tempfile.TemporaryDirectory() as tmp:
        for recording in ("retention.csv", "repeat.csv"):
            trace = Path(tmp) / f"{recording}.trace"
            subprocess.run([sys.executable, "-B", "-m", "bench.occupancy.report",
                            "--trace", trace, root / "bench/occupancy" / recording],
                           cwd=root, check=True, stdout=subprocess.DEVNULL, timeout=30)
            ok, text = judge(model, trace, "ms")
            assert ok and count(text, "every property holds") == 32, text
            prefix, mark, rest = trace.read_text().partition("held(6,6)")
            assert mark, recording
            stale = prefix + mark + rest.replace("recovered(0,0)", "recovered(0,1)", 1)
            ok, text = judge_text(model, stale, "ms")
            assert not ok and "violates recovery" in text, text


def edge_reload():
    """Three RC6 origins share one nginx admission limit across a reload."""
    model = HERE / "edge_capacity.vigil"
    directory = HERE.parents[1] / "evidence/server_build/1b9c934e/reload"
    for language in ("dotnet", "blood", "rattle"):
        row = json.loads((directory / f"{language}.json").read_text())
        assert row["drained"] and row["retired"] == 2 and row["checked"] == 56
        # Marks are ordinal. The driver's credit and access-log checks
        # account for the places. nginx internal timing is unobserved.
        lines = [f'trace "{language}"', "  from scenario 4 seed 0",
                 "  observes held, switched, filled, refused, released, upstream", "  expect holds"]
        lines.extend(f"  {mark} {i}" for i, mark in enumerate(row["events"]))
        trace = "\n".join(lines) + "\n"
        ok, text = judge_text(model, trace, "ms")
        assert ok and "every property holds" in text and "exactly these 6 marks" in text, text
        early = trace.replace("released(1) 4\n  upstream(58, 0) 5", "upstream(58, 0) 4\n  released(1) 5")
        ok, text = judge_text(model, early, "ms")
        assert not ok and "replacement" in text, text

        row = json.loads((directory / "drain" / f"{language}.json").read_text())
        assert row["listener"] == [[1, 55], [0, 55], [0, 54]]
        assert row["drained"] and row["retired"] == 2 and row["checked"] == 112
        lines = [f'trace "{language} drain"', "  from scenario 6 seed 0",
                 "  observes held, switched, filled, stopping, offline, refused, released, upstream, "
                 "drained, refilled, recovered", "  expect holds"]
        lines.extend(f"  {mark} {i}" for i, mark in enumerate(row["events"]))
        trace = "\n".join(lines) + "\n"
        ok, text = judge_text(model, trace, "ms")
        assert ok and "every property holds" in text and "exactly these 12 marks" in text, text
        early = trace.replace("drained 8\n  refilled(56) 9", "refilled(56) 8\n  drained 9")
        ok, text = judge_text(model, early, "ms")
        assert not ok and "refill" in text, text


def queue_capacity():
    """Blood split requests leave a prompt reply after the first vacancy on two builds."""
    model = HERE / "queue_capacity.vigil"
    records = (HERE / "traces/queue_capacity.jsonl").read_text().splitlines()
    for revision, line in zip(("819e2e5d", "62bf5448"), records, strict=True):
        row = json.loads(line)
        assert row["revision"] == revision and re.fullmatch("[a-f0-9]{64}", row["probe_sha256"])
        free = row["occupied"]
        accepted = free + row["free_to_accept"]
        visit = accepted + row["accept_to_worker"]
        end = visit + row["worker_to_receipt"]
        assert 0 < row["first_suffix"] <= free <= accepted <= visit <= end == row["total"]
        assert end >= 1_000_000_000, "retain the original end-to-end miss"

        # Anchor ticks to the vacancy. Floor elapsed ns only once, so
        # 999,999,999 ns fits and 1,000,000,000 ns always fails.
        def trace(accept, worker, verified):
            def tick(ns):
                return (ns - free) // 1_000_000 + (free + 999_999) // 1_000_000
            return f'''trace "Blood {revision}"
  from scenario 1 seed 0
  observes attempt, suffix, vacancy, accepted, worker, verified
  attempt(1) 0
  suffix {tick(row["first_suffix"])}
  vacancy(1) {tick(free)}
  accepted(1) {tick(accept)}
  worker(1) {tick(worker)}
  verified(1) {tick(verified)}
'''

        for finish in (end, free + 999_999_999):
            ok, text = judge_text(model, trace(accepted, visit, finish), "ms")
            assert ok and "a run of the scenario" in text, text
        late = 1_000_000_000
        for altered in (trace(accepted, visit, free + late),
                        trace(accepted + late, visit + late, end + late)):
            ok, text = judge_text(model, altered, "ms")
            assert not ok and "violates prompt" in text, text
        missing = re.sub(r"(?m)^  worker.*$", "", trace(accepted, visit, end))
        ok, text = judge_text(model, missing, "ms")
        assert not ok and "conformance" in text, text


def pacing():
    """A half-period target used to pass the pacing upper bound."""
    ok, text = judge_text(HERE / "pacing.vigil", 'trace "early"\n  origin(1) 0\n  previous(1) 14311293\n  target(1) 25000000\n  release(1) 30000000\n  checked(1) 66032902\n')
    assert not ok and "violates fixed\n" in text


def client_again():
    """Five client pools send a request again only when the model allows it."""
    trace = HERE / "traces/client_again.trace"
    ok, text = judge(HERE / "client_again.vigil", trace, "ms")
    assert ok and count(text, "every property holds") == 40, text
    recorded = trace.read_text()
    # A second send of a request with an effect, and an answer that hides the first.
    for old, new, rule in ((r"(from scenario 3 seed 0(?:\n.*){3}\n)", r"\1  sent(2) 5\n", "violates permitted"),
                           (r"(from scenario 7 seed 0(?:\n.*){3}\n  told)\(1\)", r"\1(0)", "violates honest")):
        altered, times = re.subn(old, new, recorded, count=1)
        ok, text = judge_text(HERE / "client_again.vigil", altered, "ms")
        assert times == 1 and not ok and rule in text, text


def overload_listener():
    """All three listeners keep the first grant and end a drained pipeline after one reply."""
    model = HERE / "overload_listener.vigil"
    for server in ("csharp", "blood", "rattle"):
        trace = HERE / f"traces/overload_{server}.trace"
        ok, text = judge(model, trace, "ms")
        assert ok and "every property holds" in text, text
        for before, after, rule in [("attempt(503)", "attempt(100)", "pressure"),
                                    ("finish(200)", "finish(503)", "admitted"),
                                    ("probe(3, 503)", "probe(3, 200)", "held"),
                                    ("recovered(200)", "recovered(503)", "ready"),
                                    ("eof(1)", "eof(0)", "closed")]:
            ok, text = judge_text(model, trace.read_text().replace(before, after), "ms")
            assert not ok and f"violates {rule}" in text, text


def read_cancel():
    """Native Rattle keeps earlier bytes and samples cancellation before the last refill is visible."""
    model = HERE / "read_cancel.vigil"
    for build in ("listener", "omitted"):
        rows = (HERE / "traces" / f"read_cancel_{build}.csv").read_text().splitlines()
        cases = [(kind, expired) for kind in ("fixed", "trailer", "buffer") for expired in ("0", "1")]
        for scenario, (row, case) in enumerate(zip(rows, cases, strict=True), 1):
            kind, expired, prior, delivered, trailers, started, successor = row.split(",")
            assert (kind, expired) == case, row
            # The native gate controls order. Ticks carry no measured duration.
            trace = f"""trace "{build} {kind} cancellation {expired}"
  from scenario {scenario} seed 0
  observes prefix, sample, published, handlers
  expect holds
  prefix({prior}) 0
  sample({expired}) 1
  published({delivered},{trailers}) 2
  handlers({started},{successor}) 3
"""
            ok, text = judge_text(model, trace, "ms")
            if build == "omitted" and scenario in (2, 4):
                assert not ok and "violates conformance, delivery" in text, text
            else:
                assert ok and "every property holds" in text and "a run of the scenario" in text, text


def shared_refund():
    """Stopping one listener returns only its own bytes on all three RC3 servers."""
    root = HERE.parents[1]
    revision = "36afed90a746b7d270e275e4166d9ff14231e6fb"
    builds = root / "evidence/server_build" / revision[:8]
    model = HERE / "shared_refund.vigil"
    for language, name, adapter in [
        ("dotnet", ".NET 11", "Checks.dll"),
        ("blood", "Blood", "tests/library/blood/checks"),
        ("rattle", "Native Rattle", "src/rattle/bazel-bin/handler_checks"),
    ]:
        path = builds / "refund" / f"{language}.json"
        data = json.loads(path.read_bytes())
        record = json.loads((builds / f"{language}.json").read_bytes())
        assert record["revision"] == revision and data["adapter"] == name, path
        assert data["sha256"] == record["files"][adapter], path
        if language == "dotnet":
            assert data["library_sha256"] == record["files"]["Http11.dll"], path
        trace = subprocess.check_output(
            [sys.executable, "-B", "-m", "tests.server.admission.shared_refund.orders", path],
            cwd=root, text=True)
        ok, text = judge_text(model, trace, "ms")
        assert ok and count(text, "every property holds") == count(text, "a run of the scenario") == 2, text
        # Challenge Vigil after the adapter's own validation has already passed.
        for old, new, rule in [("stopped(1,1)", "stopped(2,1)", "refund"),
                               ("stopped(1,1)", "stopped(0,1)", "refund"),
                               ("fixed_two(503)", "fixed_two(100)", "refusal")]:
            assert trace.count(old) == 1
            ok, text = judge_text(model, trace.replace(old, new), "ms")
            assert not ok and f"violates conformance, {rule}" in text, text
        # Both refusals are present. Only conformance distinguishes their order.
        swapped = trace.replace("fixed_three(503) 4\n  chunked(503) 5",
                                "chunked(503) 4\n  fixed_three(503) 5")
        ok, text = judge_text(model, swapped, "ms")
        assert not ok and count(text, "violates conformance\n") == 2, text


def request_budget():
    """A cancelled C# GET keeps a shared request permit until the task settles."""
    model = HERE / "request_budget.vigil"
    trace = HERE / "traces/request_budget.trace"
    ok, text = judge(model, trace, "ms")
    assert ok and "every property holds" in text and "a run of the scenario" in text, text
    recorded = trace.read_text()
    for before, after, rule in [("cancelled(1,0)", "cancelled(1,1)", "held"),
                                ("refused(503,0)", "refused(100,0)", "refusal"),
                                ("returned(1)", "returned(0)", "refund")]:
        ok, text = judge_text(model, recorded.replace(before, after), "ms")
        assert not ok and f"violates conformance, {rule}" in text, text


def connection_budget():
    """C#, Blood and native Rattle share slots through drain, hosted exit and failed bind."""
    model = HERE / "connection_budget.vigil"
    recorded = (HERE / "traces/connection_budget.trace").read_text()
    for file in ("connection_budget.trace", "connection_budget_blood.trace", "connection_budget_rattle.trace"):
        trace = HERE / "traces" / file
        ok, text = judge(model, trace, "ms")
        assert ok and "every property holds" in text and "a run of the scenario" in text, text
        assert trace.read_text().split("\n\n", 1)[1] == recorded.split("\n\n", 1)[1]
    for before, after, rule in [("draining(0)", "draining(2)", "held"),
                                ("shortfall(1)", "shortfall(0)", "whole"),
                                ("failed_bind(5)", "failed_bind(3)", "rollback")]:
        ok, text = judge_text(model, recorded.replace(before, after), "ms")
        assert not ok and f"violates conformance, {rule}" in text, text
    # The two counts agree. Only replay catches the swapped observations.
    swapped = recorded.replace("cancelled(1) 6\n  shortfall(1) 7", "shortfall(1) 6\n  cancelled(1) 7")
    ok, text = judge_text(model, swapped, "ms")
    assert not ok and "violates conformance\n" in text, text


if __name__ == "__main__":
    for check in [shutdown, reuse, replay, response_credit, idle_retry, idle_race, drain_window, park, body_credit, listener_outcomes,
                  native_listeners, origin_restart, supervisor_takeover, origin_service, service_reload, service_queue, early_takeover, download_takeover, proxy_queue, generation_credit, upload_idle,
                  dial_release, continue_order, writer_pressure, producer_exit, mixed_replies, mixed_stop, stop_race, stop_cut, writer_reuse, occupancy_memory, queue_capacity, pacing, client_again, overload_listener,
                  connection_budget, request_budget, shared_refund, read_cancel, edge_reload]:
        check()
        print("ok  ", " ".join(check.__doc__.split(".")[0].split()))
