"""Run the implementation-independent proofs and models, or export the starter kit."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
MODULES = ("AddressLimit", "Forward", "Handoff", "Relay", "EchoRelay", "HandoffReads", "Upgrade", "HandoffDecision", "ConnectPolicy", "ServerHandoff",
           "Sections", "RequestLineSplit", "StrictLine", "SectionWire", "FieldWire", "UpgradeFields", "UpgradeMember", "Policy", "Pressure", "Chunks", "ChunkSafety", "Writes", "Trailers", "TrailerPairs", "TrailerBody",
           "InterruptedTrailers", "Outstanding", "PhaseClock", "VectoredWrite", "PipelineWrite", "DelayedDelivery", "Retirement", "SwitchDeadline", "ClientPipeline", "ClientReuse", "ClientBoundary", "ReadEnd", "Download", "ClientWindow", "Duplex", "UploadPolicy",
           "Expect", "ContinueWait", "SourceRead", "RequestEnd", "StreamLength", "StreamCommit", "BodyBudget", "BodyStorage", "Shutdown", "ReadShutdown", "ReaderDeadlines", "ReadPublication", "EarlyHints")
TLC = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"


def export(path):
    files = [f"lean/{name}.lean" for name in MODULES]
    files += [f"tla/{name}.{ext}" for name in ("AddressLimit", "Forward", "Switch", "Connect", "ClosePolicy", "EchoRelay", "Reuse", "ClientPipeline", "ContinuePipeline", "PipelineWrite", "DelayedDelivery", "Retirement", "PipelineSwitch", "RequestEnd", "Admission", "Duplex", "TimedContinue", "Pressure", "Recovery", "SlotFailure", "Startup", "Activation", "Dispatch", "Shutdown", "ReadShutdown", "ReaderDeadlines", "ReadPublication", "Writers", "ClientEOF") for ext in ("tla", "cfg")]
    files += ["tla/ContinuePipelineWait.cfg", "tla/ContinuePipeline.md", "lean/ShutdownDecision.lean", "conformance/ShutdownAction.lean"]
    files += ["conformance/" + name for name in
              ("README.md", "UpgradeOracle.lean", "UpgradeAdapter.lean", "UpgradeControl.lean", "upgrade_fields.py", "server_handoff.py", "ServerHandoffAdapter.lean", "ServerHandoffStatus.lean", "handoff.py", "HandoffAdapter.lean", "HandoffStatus.lean", "framing.py", "download.py", "source.py", "request_body.py", "pipeline.py", "pipeline_write.py", "pipeline_pressure.py", "writer_pressure.py", "switch_failure.py", "echo_relay.py", "tunnel.py", "forward.py", "close_policy.py", "CloseStatus.lean", "pipeline_handoff.py", "window.py", "Adapter.lean", "ClientAdapter.lean", "ReuseAdapter.lean", "UploadAdapter.lean",
               "ContinueAdapter.lean", "PressureAdapter.lean", "ShutdownAdapter.lean",
               "project.json", "cases.json", "run.py", "continue_pipeline.py", "test_continue_pipeline.py", "suite.py", "shutdown.py", "check.py", "test_runner.py")]
    files += ["tests/library/outcomes.py", "spec/vigil/native_listeners.vigil"]
    with zipfile.ZipFile(path, "x") as bundle:
        for name in sorted(files):
            bundle.writestr(zipfile.ZipInfo(name), (ROOT / name).read_bytes())
    print(path, hashlib.sha256(path.read_bytes()).hexdigest())


def check_exact_fit(work):
    # Leave a zero-length slice behind on an exact write. Flattening hides it.
    model = (work / "VectoredWrite.lean").read_text()
    if model.count("if n < b.length then") != 1:
        raise RuntimeError("Missing vectored write boundary")
    changed = work / "KeepEmpty.lean"
    changed.write_text(model.replace("if n < b.length then", "if n ≤ b.length then"))
    result = subprocess.run(["lean", changed.name], cwd=work, text=True, timeout=240,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    assumptions = dict(re.findall(r"'VectoredWrite\.(\w+)' depends on axioms: \[(.*?)\]", result.stdout))
    failed = {name for name, axioms in assumptions.items() if "sorryAx" in axioms}
    if (result.returncode != 1 or failed != {"drained"} or result.stdout.count("error:") != 1
            or not {"suffix", "conservation", "exactOutput"} <= assumptions.keys()):
        raise RuntimeError("Unexpected result for the exact-fit control\n" + result.stdout)
    print("Keeping an empty slice preserved the bytes. Lean rejected the cursor at drained.")


def check_lifetime(work):
    """Keep the ledger arithmetic intact and change only when the refund occurs."""
    model = (work / "BodyBudget.lean").read_text()
    controls = {
        "Early": (".cleanup => (.continuation, n)", ".cleanup => (.returned, n+1)"),
        "Lost": ("(.continuation, n), .settle => (.returned, n+1)",
                 "(.continuation, n), .settle => (.returned, n)"),
    }
    for name, (old, new) in controls.items():
        if model.count(old) != 1:
            raise RuntimeError(f"Missing {name} refund transition")
        changed = work / f"{name}Refund.lean"
        changed.write_text(model.replace(old, new))
        result = subprocess.run(["lean", changed.name], cwd=work, text=True, timeout=240,
                                env=dict(os.environ, LEAN_PATH=str(work)),
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        claims = dict(re.findall(r"'BodyBudget\.([\w.]+)' depends on axioms: \[(.*?)\]", result.stdout))
        if (result.returncode != 1 or result.stdout.count("error:") != 1
                or "sorryAx" not in claims.get("Lifetime.refunds", "")
                or "conserved" not in claims or "sorryAx" in claims["conserved"]):
            raise RuntimeError(f"Unexpected {name} refund result\n" + result.stdout)
        print(f"{name} refund broke lifetime but preserved the abstract counter proof.")


def proofs(work, adapter, client, reuse, upload, gate, pressure, shutdown, action, handoff, server_handoff, upgrade):
    def compile_module(name):
        result = subprocess.run(["lean", "-o", name + ".olean", name + ".lean"],
                                text=True, cwd=work, env=dict(os.environ, LEAN_PATH=str(work)),
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=240)
        if result.returncode or "sorryAx" in result.stdout:
            raise RuntimeError(result.stdout)
        if name in ("AddressLimit", "Pressure", "VectoredWrite", "RequestLineSplit", "Forward", "Check", "ConnectPolicy", "EchoRelay", "SwitchDeadline", "Retirement", "DelayedDelivery", "PipelineWrite", "ClientPipeline", "ReadShutdown", "ReaderDeadlines", "ReadPublication", "EarlyHints", "ShutdownDecision", "ClientBoundary", "ReadEnd", "Download", "SourceRead", "RequestEnd", "HandoffReads", "UpgradeFields", "UpgradeMember", "UpgradeControl"):
            claims = ("upgradeRoles", "upgradeCombine", "serverHandoff", "clientHandoff", "candidateExact", "candidateCommit", "candidateSegmentation", "candidateFits", "candidateProbes",
                          "clientReady", "clientSuffix", "clientWindow", "clientCursor", "clientLostByte", "uploadStops", "continueStarts",
                          "shutdownLive", "shutdownOther", "pressureProgress", "Pressure.stalled", "Pressure.enabledIff")
            if name == "AddressLimit":
                claims = ("AddressLimit.exact", "AddressLimit.independent", "AddressLimit.restored")
            if name == "Pressure":
                claims = tuple("Pressure.Recovery." + theorem for theorem in
                               ("prefixCounts", "refill", "stuck", "noDoubleRelease"))
                claims += tuple("Pressure.Startup." + theorem for theorem in
                                ("failedLaunch", "allReady", "earlyReadyStalls"))
            if name == "VectoredWrite":
                claims = tuple("VectoredWrite." + theorem for theorem in
                               ("suffix", "drained", "conservation", "exactOutput", "decreases", "headOnly", "emptySlice"))
            if name == "RequestLineSplit":
                claims = tuple("RequestLineSplit." + theorem for theorem in
                               ("roundTrip", "exact", "exactlyTwo", "unique"))
            if name == "Forward":
                claims = ("Forward.boundary", "Forward.roundtrip", "Forward.agreement", "Forward.distinct", "Forward.route")
            if name == "ReadShutdown":
                claims = ("ReadShutdown.permitted", "ReadShutdown.renewed")
            if name == "EarlyHints":
                claims = tuple("EarlyHints." + theorem for theorem in
                               ("interval", "excess", "allowance", "partialStops", "pipeline", "omission"))
            if name == "ReadPublication":
                claims = tuple("ReadPublication." + theorem for theorem in
                               ("authorization", "copyExact", "published", "rejected", "responseIff",
                                "stopped", "framing", "resampleFails"))
            if name == "ReaderDeadlines":
                claims = tuple("ReaderDeadlines." + theorem for theorem in
                               ("cutoffs", "independent", "noRenewal", "terminal", "expiration",
                                "singleton", "finishPlan", "expirePlan", "earliestFails"))
            if name == "ShutdownDecision":
                claims = ("ShutdownDecision.actions", "ShutdownDecision.preserves")
            if name == "UpgradeControl":
                claims = ("UpgradeControl.fresh", "UpgradeControl.split", "UpgradeControl.rejected")
            if name == "UpgradeMember":
                claims = ("UpgradeMember.partition", "UpgradeMember.suffix", "UpgradeMember.grammar",
                          "UpgradeMember.matchesHit", "UpgradeMember.exact", "UpgradeMember.delivery",
                          "UpgradeMember.firstOnly", "UpgradeMember.lastLoses")
            if name == "UpgradeFields":
                claims = ("UpgradeFields.join", "UpgradeFields.accumulate", "UpgradeFields.repeated",
                          "UpgradeFields.exact", "UpgradeFields.compose", "UpgradeFields.combine", "UpgradeFields.roles")
            if name == "HandoffReads":
                claims = ("HandoffReads.partition", "HandoffReads.ownership", "HandoffReads.refused")
            if name == "ConnectPolicy":
                claims = ("ConnectPolicy.switchOwner", "ConnectPolicy.policy", "ConnectPolicy.owner", "ConnectPolicy.unchanged")
            if name == "EchoRelay":
                claims = ("EchoRelay.exact", "EchoRelay.afterSwitch", "EchoRelay.repeatByte")
            if name == "SwitchDeadline":
                claims = ("SwitchDeadline.exact", "SwitchDeadline.lastGap")
            if name == "Retirement":
                claims = ("Retirement.firstOwner", "Retirement.uniqueOwner", "Retirement.cancelled")
            if name == "DelayedDelivery":
                claims = ("DelayedDelivery.segment", "DelayedDelivery.twoOrders", "DelayedDelivery.splitPrefix")
            if name == "PipelineWrite":
                claims = ("PipelineWrite.exactPrefix", "PipelineWrite.boundary", "PipelineWrite.replay",
                          "PipelineWrite.permission", "PipelineWrite.late")
            if name == "ClientPipeline":
                claims = ("ClientPipeline.owner", "ClientPipeline.idle", "ClientPipeline.closingPrefix",
                          "ClientPipeline.interim", "ClientPipeline.queue", "ClientPipeline.indexBound",
                          "ClientPipeline.readyAfter")
            if name == "RequestEnd":
                claims = ("RequestEnd.exact", "RequestEnd.split", "RequestEnd.suffix",
                          "RequestEnd.unfinished", "RequestEnd.incomplete")
            if name == "SourceRead":
                claims = ("SourceRead.bounds", "SourceRead.ownership", "SourceRead.sameWire")
            if name == "Download":
                claims = ("Download.order", "Download.segmentation", "Download.receipt", "Download.reuse",
                          "Download.tooLate", "Download.lastLF")
            if name == "ReadEnd":
                claims = ("ReadEnd.observes", "ReadEnd.publication", "ReadEnd.ready", "ReadEnd.distinguish")
            if name == "ClientBoundary":
                claims = ("ClientBoundary.segmented", "ClientBoundary.delivery", "ClientBoundary.reuse",
                          "ClientBoundary.ambiguous")
            for claim in claims:
                if f"'{claim}' does not depend on any axioms" in result.stdout:
                    continue
                match = re.search(rf"'{re.escape(claim)}' depends on axioms: \[(.*?)\]", result.stdout, re.S)
                if not match or set(match[1].split(", ")) - {"propext", "Classical.choice", "Quot.sound"}:
                    raise RuntimeError("Unexpected assumptions for " + claim + "\n" + result.stdout)
        print(result.stdout, end="")

    for name in MODULES:
        shutil.copyfile(ROOT / "lean" / (name + ".lean"), work / (name + ".lean"))
        compile_module(name)
    check_exact_fit(work)
    check_lifetime(work)
    shutil.copyfile(upgrade, work / "UpgradeAdapter.lean")
    compile_module("UpgradeAdapter")
    shutil.copyfile(HERE / "UpgradeControl.lean", work / "UpgradeControl.lean")
    compile_module("UpgradeControl")
    shutil.copyfile(server_handoff, work / "ServerHandoffAdapter.lean")
    compile_module("ServerHandoffAdapter")
    shutil.copyfile(handoff, work / "HandoffAdapter.lean")
    compile_module("HandoffAdapter")
    shutil.copyfile(action, work / "ShutdownAction.lean")
    compile_module("ShutdownAction")
    shutil.copyfile(ROOT / "lean/ShutdownDecision.lean", work / "ShutdownDecision.lean")
    compile_module("ShutdownDecision")
    shutil.copyfile(adapter, work / "Adapter.lean")
    compile_module("Adapter")
    shutil.copyfile(client, work / "ClientAdapter.lean")
    compile_module("ClientAdapter")
    shutil.copyfile(reuse, work / "ReuseAdapter.lean")
    compile_module("ReuseAdapter")
    shutil.copyfile(upload, work / "UploadAdapter.lean")
    compile_module("UploadAdapter")
    shutil.copyfile(gate, work / "ContinueAdapter.lean")
    compile_module("ContinueAdapter")
    shutil.copyfile(pressure, work / "PressureAdapter.lean")
    compile_module("PressureAdapter")
    shutil.copyfile(shutdown, work / "ShutdownAdapter.lean")
    compile_module("ShutdownAdapter")
    (work / "Check.lean").write_text("""import Adapter
import BodyBudget
import StreamCommit
import ClientAdapter
import ReuseAdapter
import UploadAdapter
import ContinueAdapter
import PressureAdapter
import ShutdownAdapter
import HandoffAdapter
import ServerHandoffAdapter
import UpgradeAdapter

def upgradeRoles := UpgradeFields.roles (read := UpgradeCandidate.read) UpgradeCandidate.refines
  (server := ServerCandidate.eligible) (client := HandoffCandidate.gate)
  ServerCandidate.refines HandoffCandidate.refines
def upgradeCombine := UpgradeFields.combine (read := UpgradeCandidate.read) UpgradeCandidate.refines
#print axioms upgradeRoles
#print axioms upgradeCombine

def serverHandoff := ServerHandoff.owner (gate := ServerCandidate.eligible) ServerCandidate.refines
#print axioms serverHandoff

-- Apply the exact ownership theorem to the candidate decision.
def clientHandoff := HandoffDecision.owner (gate := HandoffCandidate.gate) HandoffCandidate.refines
#print axioms clientHandoff

open ShutdownCandidate in
theorem shutdownLive (xs : List Shutdown.Event) (s : State) (i : Nat) :
    live (xs.foldl step s) i ↔ live s i ∧ .retire i ∉ xs ∧
      (xs.map Shutdown.duration).sum < left s :=
  Shutdown.exact refines xs s i (fun h => Nat.sub_pos_of_lt h.2)

open ShutdownCandidate in
theorem shutdownOther (before after : List Shutdown.Event) (s : State)
    (i j : Nat) (different : i ≠ j) :
    live ((before ++ .retire j :: after).foldl step s) i ↔
      live ((before ++ after).foldl step s) i :=
  Shutdown.otherRetires refines before after s i j different (fun h => Nat.sub_pos_of_lt h.2)

#print axioms shutdownLive
#print axioms shutdownOther

open Pressure in
theorem pressureProgress (size window : Nat) (trace : Nat → State)
    (valid : Valid size window (trace 0))
    (work : ∀ i, (∃ t, Step PressureCandidate.gate size window (trace i) t) →
      0 < (trace i).remaining → Step PressureCandidate.gate size window (trace i) (trace (i+1))) :
    ∃ i, i ≤ cost size window (trace 0) ∧ (trace i).remaining = 0 :=
  progress PressureCandidate.openGate size window trace valid work

#print axioms pressureProgress
#print axioms Pressure.stalled
#print axioms Pressure.enabledIff

theorem continueStarts (n : Nat) (xs : List ContinueWait.Input) :
    Expect.emissions false (ContinueWait.events ContinueCandidate.gate n xs) = 1 ↔
      ContinueWait.permitted n xs :=
  ContinueWait.exactly ContinueCandidate.refines n xs

#print axioms continueStarts

theorem uploadStops {n w : Nat} {s t : Duplex.State} (v : Duplex.valid n w s)
    (seen : 0 < s.seen) (halt : UploadCandidate.stop s.seen true = true)
    (action : Duplex.step n w s t) : t.sent = s.sent ∧ t.seen = 413 :=
  UploadPolicy.noFurtherWrites UploadCandidate.refines v seen halt action

#print axioms uploadStops

open ClientCandidate in
theorem clientReady {α : Type} (method : α) (es : List Outstanding.Event) :
    ready (es.foldl step begin) = true ↔ ClientReuse.CanSend method es :=
  (refines es).trans (ClientReuse.exactly method es).symm

open ClientCandidate in
theorem clientSuffix {α : Type} (method : α) (es : List Outstanding.Event)
    (extra : Outstanding.Event) (ok : ready (es.foldl step begin) = true) :
    ¬ready ((es ++ [extra]).foldl step begin) = true := by
  rw [clientReady method]
  exact ClientReuse.suffix method es extra ((clientReady method es).mp ok)

-- Both adapters must agree, even when the last read crosses the boundary.
open ClientWindow ClientBoundary ClientCandidate in
theorem clientWindow (m : Mode) (h f : Nat) (reads : List Nat) (interim : Nat) :
    finish ReuseCandidate.gate m h f reads = true ↔
      ready ((List.replicate interim Outstanding.Event.info ++
        [classify m h f (reads.sum - (h + f)) reads]).foldl step begin) = true :=
  (queue ReuseCandidate.refines m h f reads interim).trans (clientReady 1 _).symm

theorem clientLostByte (h f : Nat) :
    ReuseCandidate.gate false 0 = true ∧
      ClientWindow.finish ReuseCandidate.gate .persistent h f [h, f + 1] = false :=
  ClientWindow.lostByte ReuseCandidate.refines h f

theorem clientCursor {reads pos limit h f}
    (state : ClientWindow.Cursor reads (h + f) pos limit) (closing : Bool) :
    ReuseCandidate.gate closing (limit - pos) = true ↔ closing = false ∧ reads.sum = h + f :=
  ClientWindow.caller ReuseCandidate.refines state closing

#print axioms clientCursor
#print axioms clientWindow
#print axioms clientLostByte
#print axioms clientReady
#print axioms clientSuffix

theorem candidateExact (writes : List Nat) (n : Nat) :
    StreamLength.run Candidate.step n writes = some 0 ↔ writes.sum = n :=
  StreamLength.exact Candidate.refines writes n

theorem candidateCommit (length : Option Nat) (events : List StreamCommit.Event) :
    StreamCommit.complete (events.foldl (StreamCommit.advance Candidate.step) (.active length)) ↔
      ∃ size, StreamCommit.total events = some size ∧ (length = none ∨ length = some size) :=
  StreamCommit.exact Candidate.refines length events

theorem candidateSegmentation (a b : List Nat) (same : a.sum = b.sum) (n : Nat) :
    StreamLength.run Candidate.step n a = StreamLength.run Candidate.step n b :=
  StreamLength.segmented Candidate.refines a b same n

theorem candidateFits {capacity free live}
    (r : BodyBudget.Reachable Candidate.step capacity free live) (n : Nat) :
    (Candidate.step free n).isSome = true ↔ live.sum + n ≤ capacity :=
  BodyBudget.fits Candidate.refines r n

theorem candidateProbes (free n : Nat) :
    (Candidate.step free (n+1) = none ∧ (Candidate.step free n).isSome = true ↔ free = n) ∧
    ((∃ left, Candidate.step free n = some left ∧ Candidate.step left 1 = none) ↔ free = n) :=
  BodyBudget.probes Candidate.refines free n

#print axioms candidateProbes
#print axioms candidateCommit
#print axioms candidateFits
#print axioms candidateExact
#print axioms candidateSegmentation
""")
    compile_module("Check")


def handoff_oracle(work):
    import close_policy
    from handoff import status_cases
    from server_handoff import decisions

    import upgrade_fields

    def compare(module, expected, label, data=""):
        shutil.copyfile(HERE / module, work / module)
        run = subprocess.run(["lean", "--run", module], cwd=work, input=data,
                             env=dict(os.environ, LEAN_PATH=str(work)), text=True, timeout=120,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if run.returncode:
            raise RuntimeError(run.stdout)
        answers = run.stdout.splitlines()
        for row, actual in zip(expected, answers, strict=True):
            if actual != row:
                raise RuntimeError(f"observer {row}, Lean {actual}")
        print(f"Lean and observer agreed on {len(answers)} {label}.")

    compare("HandoffStatus.lean", (f"{c[0]} {c[4]}" for c in status_cases()),
            "CONNECT and Upgrade status decisions")
    compare("CloseStatus.lean", (f"{m} {int(a)} {s} {s if ok else 'failed'}"
                                 for m, a, s, _, ok in close_policy.status_cases()),
            "closing CONNECT and Upgrade decisions")
    compare("ServerHandoffStatus.lean", (f"{c.name} {c.status}" for c in decisions()),
            "server handoff decisions")
    rows = list(upgrade_fields.cases())
    # Pass only the actual field-value octets. The oracle receives no
    # item classifications, line counts, expected decisions or case names.
    data = "".join(" ".join(",".join(map(str, v)) or "-" for v in row.values) + "\n" for row in rows)
    compare("UpgradeOracle.lean", (f"{row.server} {row.client}" for row in rows),
            "raw Upgrade field lists for both roles", data)


def eof_oracle(work):
    # Transfer only numeric lengths and a closed vocabulary into Lean.
    # Independently compare all scheduling decisions, including reuse.
    from run import CASES, eof_observation, wire
    rows = []
    observations = []
    for case in json.loads(CASES.read_text())["cases"]:
        if not case["id"].startswith("eof."):
            continue
        mode = case["boundary"]
        if mode not in ("eof", "closing", "persistent"):
            raise ValueError(mode)
        head, framed, decoded = (len(wire(case[k])) for k in ("head", "encoded", "decoded"))
        rows.append(f"(.{mode}, {head}, {framed}, {decoded})")
        for cut in range(head + framed + 1):
            fin, reuse, output = eof_observation(case, cut)
            if not reuse and output.startswith(b"failed "):
                state = "fail"
            else:
                first = output.split(b"\\n", 1)[0].split()
                state = ("reuse " if reuse else "retire ") + first[1].decode("ascii")
            observations.append((case["id"], cut, ("fin " if fin else "open ") + state))
    if not rows:
        raise ValueError("missing EOF observations")
    source = """import ClientBoundary
open ClientBoundary
def inputs : List (Mode × Nat × Nat × Nat) := [""" + ", ".join(rows) + """]
def main : IO Unit := do
  for (mode, head, framed, decoded) in inputs do
    for cut in [0:head + framed + 1] do
      let size := if mode = .eof then cut - head else decoded
      let transport := if mode = .eof || cut < head + framed then "fin" else "open"
      match classify mode head framed 0 (List.replicate cut 1) with
      | .fault => IO.println s!"{transport} fail"
      | .final => IO.println s!"{transport} reuse {size}"
      | .peerClose => IO.println s!"{transport} retire {size}"
      | .info => throw (IO.userError "no terminal decision")
"""
    (work / "Cuts.lean").write_text(source)
    run = subprocess.run(["lean", "--run", "Cuts.lean"], cwd=work, env=dict(os.environ, LEAN_PATH=str(work)),
                         text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
    if run.returncode:
        raise RuntimeError(run.stdout)
    for (name, cut, expected), actual in zip(observations, run.stdout.splitlines(), strict=True):
        if actual != expected:
            raise RuntimeError(f"{name} cut {cut}: observer {expected}, Lean {actual}")
    print(f"Lean and observer agreed on {len(observations)} response cuts, lengths and reuse decisions.")

    # Independently simulate fixed-width reads in Lean. The Python observer
    # rounds up to the last read instead. Both must agree on count and state.
    from window import schedules
    source = """import ReuseAdapter
open ClientBoundary
def inputs : List (Mode × Nat × Nat × Nat) := [""" + ", ".join(rows) + """]
def main : IO Unit := do
  for (mode, head, framed, _) in inputs do
    if mode == .eof then continue
    for extra in [0:2] do
      let wire := head + framed + extra
      for width in [1:wire + 1] do
        let mut reads := []
        let mut count := 0
        for _ in [0:wire] do
          if count ≥ head + framed then break
          let n := min width (wire - count)
          reads := n :: reads
          count := count + n
        let allow := ClientWindow.finish ReuseCandidate.gate mode head framed reads.reverse
        let state := if allow then "ready" else "refused"
        IO.println s!"{count} {state}"
"""
    (work / "Window.lean").write_text(source)
    result = subprocess.run(["lean", "--run", "Window.lean"], cwd=work, env=dict(os.environ, LEAN_PATH=str(work)),
                            text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
    if result.returncode:
        raise RuntimeError(result.stdout)
    lines = result.stdout.splitlines()
    for (label, _, output), actual in zip(schedules(), lines, strict=True):
        expected = output.split(" ", 2)[2]
        if actual != expected:
            raise RuntimeError(f"{label}: observer {expected}, Lean {actual}")
    print(f"Lean and observer agreed on {len(lines)} controlled read counts and reuse decisions.")

    from window import endings
    source = """import ReadEnd
open ClientBoundary ReadEnd
def inputs : List (Mode × Nat × Nat × Nat) := [""" + ", ".join(rows) + """]
def main : IO Unit := do
  for (mode, head, framed, decoded) in inputs do
    for cut in [0:head + framed + 1] do
      for signal in [Ending.fin, Ending.error] do
        let widths := if cut > 1 then [1, cut] else [1]
        for width in widths do
          let reads := List.replicate (cut / width) width
          let observed := if !needsRead mode head framed reads then "unread"
            else if signal == .fin then "fin" else "error"
          let size := if mode == .eof then cut - head else decoded
          let outcome := Outstanding.run [1] [result mode head framed reads signal]
          let publication := if outcome.delivered.isEmpty then "failed" else toString size
          let state := if outcome.stopped then "refused" else "ready"
          IO.println s!"{publication} {reads.sum} {state} {observed}"
"""
    (work / "Signals.lean").write_text(source)
    result = subprocess.run(["lean", "--run", "Signals.lean"], cwd=work, env=dict(os.environ, LEAN_PATH=str(work)),
                            text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
    if result.returncode:
        raise RuntimeError(result.stdout)
    lines = result.stdout.splitlines()
    for (label, _, output), actual in zip(endings(), lines, strict=True):
        status, body, suffix = output.split(" ", 2)
        length = 0 if body == "-" else len(bytes.fromhex(body))
        expected = f"{'failed' if status == 'failed' else length} {suffix}"
        if actual != expected:
            raise RuntimeError(f"{label}: observer {expected}, Lean {actual}")
    print(f"Lean and observer agreed on {len(lines)} read endings, lengths and reuse decisions.")


def client_control(work):
    # Mutate only the bundled example. Reject a parse error or unrelated
    # failure as evidence. Lean must refute the one-event witness.
    source = (HERE / "ClientAdapter.lean").read_text()
    branch = "| .awaiting, .final =>"
    if source.count(branch) != 1:
        raise RuntimeError("missing example transition")
    changed = source.replace(branch, "| .awaiting, .peerClose " + branch)
    (work / "Changed.lean").write_text(changed)
    result = subprocess.run(["lean", "Changed.lean"], cwd=work, env=dict(os.environ, LEAN_PATH=str(work)),
                            text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=240)
    if result.returncode != 1 or not re.search(
            r"proved that the proposition\s+ready .*\[Event.peerClose\].* = false\s+is false", result.stdout):
        raise RuntimeError("missing client counterexample\n" + result.stdout)
    print("Changed client incorrectly reuses a closing response. Lean rejected [peerClose].")


def model(work, jar):
    if hashlib.sha256(jar.read_bytes()).hexdigest() != TLC:
        raise ValueError("unexpected TLC jar")
    run_models(work, jar)


def run_models(work, jar):
    check_model(work, jar, "Switch", {"cr": "HeadComplete", "token": "Consent", "advert": "Consent",
                                     "unsolicited": "Consent", "discard": "Exact"})
    check_model(work, jar, "Switch", {"discard": None}, omit="Exact")
    check_model(work, jar, "ClosePolicy", {"scope": "Safe", "skip": "Safe",
                                          "framing": "Safe", "never": "Useful"})
    check_model(work, jar, "ClosePolicy", {"scope": None}, omit="Safe")
    check_model(work, jar, "Forward", {"peer": "Agreement", "stale": "Destination", "slash": "Resource"})
    check_model(work, jar, "Forward", {"peer": None}, omit="Agreement")
    check_model(work, jar, "Connect", {"default": "Destination", "early": "Boundary",
                                      "denied": "Grant", "ignore": "Grant", "strict": "Accept"})
    check_model(work, jar, "Connect", {"default": None}, omit="Destination")
    check_model(work, jar, "EchoRelay", {"early": "Exact", "short": "Exact", "repeat": "Exact", "wait": "deadlock"})
    check_model(work, jar, "EchoRelay", {"early": None, "short": None, "repeat": None}, omit="Exact")
    check_model(work, jar, "Retirement", {"ignore": "Sampled", "steal": "OneOwner", "early": "Joined",
                                           "mask": "Primary", "reset": "Primary", "hide": "Primary",
                                           "absolute": "Absolute"})
    check_model(work, jar, "Retirement", {"mask": None, "reset": None, "hide": None}, omit="Primary")
    check_model(work, jar, "DelayedDelivery", {"early": "Boundary", "stale": "Snapshot", "retry": "NoReplay",
                "fence": "Fence", "oldOnly": "OldOnly", "newOnly": "NewOnly"})
    check_model(work, jar, "DelayedDelivery", {"stale": None}, omit="Snapshot")
    check_model(work, jar, "PipelineWrite", {"lateWrite": "NoFlush", "lateFlush": "Receive", "reuse": "Retire"})
    check_model(work, jar, "PipelineWrite", {"lateWrite": None}, omit="NoFlush")
    check_model(work, jar, "PipelineSwitch", {"extra": "Permission", "early": "Accepted", "retire": "Useful"})
    check_model(work, jar, "PipelineSwitch", {"extra": None}, omit="Permission")
    check_continue_pipeline(work, jar)
    check_model(work, jar, "ClientPipeline", {"hint": "Owner", "suffix": "Drained",
                 "short": "Reported", "serial": "deadlock"})
    check_model(work, jar, "ClientPipeline", {"short": None}, omit="Reported")
    check_model(work, jar, "RequestEnd", {"partial": "Boundary", "zero": "Boundary",
                "always": "Useful", "wait": "deadlock"})
    check_model(work, jar, "RequestEnd", {"always": None}, omit="Useful")
    check_model(work, jar, "Reuse", {"zero": "Complete", "data": "Boundary", "close": "Persistence"})
    check_model(work, jar, "ClientEOF", {"skip": "Drained", "short": "Published", "wait": "deadlock",
                "late": "OnWire", "retire": "Reported", "report": "Reported", "swallow": "Published"})
    check_model(work, jar, "ClientEOF", {"swallow": None}, omit="Published")
    check_model(work, jar, "ClientEOF", {"report": None}, omit="Reported")
    check_model(work, jar, "Admission", {"race": "Bound", "early": "Accounting", "leak": "Accounting"})
    check_model(work, jar, "AddressLimit", {"stale": "Bound", "global": "Eligible", "denyA": "Eligible",
                                           "leak": "Accounting", "early": "Accounting"})
    check_model(work, jar, "AddressLimit", {"global": None, "denyA": None}, omit="Eligible")

    check_model(work, jar, "Duplex", {"serial": "deadlock", "late": "deadlock",
                                      "hint": "NoHintStop", "partial": "Complete"})

    check_model(work, jar, "TimedContinue", {"twice": "Once", "partial": "NoPartial",
                                             "hint": "NoHint", "reset": "Deadline"})

    check_model(work, jar, "Pressure", {"serial": "deadlock", "leak": "deadlock",
                                        "short": "Ordered", "overbook": "Capacity"})
    check_model(work, jar, "Pressure", {"overbook": None}, omit="Capacity")
    check_model(work, jar, "Recovery", {"early": "Held", "overbook": "Bound",
                                        "serial": "Independent", "leak": "deadlock"})
    check_model(work, jar, "Recovery", {"early": None}, omit="Held")
    check_slot_failure(work, jar)
    check_activation(work, jar)
    check_model(work, jar, "Startup", {"early": "Ready", "skip": "Joined", "hold": "deadlock", "role": "Roles"})
    check_model(work, jar, "Startup", {"skip": None}, omit="Joined")
    check_model(work, jar, "Startup", {"role": None}, omit="Roles")

    check_model(work, jar, "Dispatch", {"inline": "deadlock", "zero": "deadlock",
                                        "early": "NoExtraGrant", "double": "NoExtraGrant", "leak": "Returned"})
    check_model(work, jar, "Dispatch", {"double": None}, omit="NoExtraGrant")
    check_model(work, jar, "Shutdown", {"late": "NoSuccessor", "zero": "Completion",
               "early": "Grace", "renew": "OneDeadline", "rebind": "Quiescent", "persist": "Announce"})
    check_model(work, jar, "Shutdown", {"late": None}, omit="NoSuccessor")
    check_model(work, jar, "ReadShutdown", {"renew": "OriginalBudget", "publish": "Publication",
                                           "blame": "Accounting"})
    check_model(work, jar, "ReadShutdown", {"renew": None}, omit="OriginalBudget")
    check_reader_deadlines(work, jar)
    check_read_publication(work, jar)
    check_model(work, jar, "Writers", {"serial": "Independent", "swap": "OwnWindow",
                "cascade": "Grace", "renew": "OneBudget", "early": "Accounted"})
    check_model(work, jar, "Writers", {"serial": None}, omit="Independent")

    # A leaked reservation obeys the upper bound and can finish every peer.
    check_model(work, jar, "Admission", {"leak": None}, omit="Accounting")


def check_activation(work, jar):
    check_model(work, jar, "Activation", {"shutdown": "SharedSocket", "drop": "PreserveQueue",
                                         "abort": "KeepGranted", "late": "NoLate",
                                         "twice": "Once", "serial": "deadlock"})
    check_model(work, jar, "Activation", {"drop": None}, omit="PreserveQueue")


def check_cascade_trace(output):
    # 300 ms per tick. Only reader 1 is due, but the altered host
    # fails both younger readers, even before reader 2 can finish.
    from shutdown import READ_AGE_MS, READ_BUDGET_MS, READ_GRACE_MS, STAGGERED
    before, after = [dict(re.findall(r"(\w+) = (.+)", state))
                     for state in output.split("State ")[-2:]]
    expected = {"now": "8", "graceEnd": "10", "bodyEnd": "<<8, 12, 12>>",
                "secondAt": "9", "thirdAt": "0", "progressed": "TRUE",
                "completed": "{}", "failed": "{1, 2, 3}", "host": '"draining"'}
    if before.get("failed") != "{}" or any(after.get(k) != v for k, v in expected.items()):
        raise RuntimeError("unexpected shared cancellation trace\\n" + output)
    if (READ_AGE_MS, READ_BUDGET_MS, READ_GRACE_MS) != (4 * 300, 8 * 300, 6 * 300):
        raise RuntimeError("reader clocks diverged from the model")
    cases = json.loads((HERE / "cases.json").read_text())["cases"]
    for phase in ("olderFixed", "olderTrailers"):
        label = f"shutdown.{phase}.expire"
        case, = [c for c in cases if c["id"] == label]
        if phase not in STAGGERED or case["phase"] != phase or case["expire"] is not True:
            raise RuntimeError("missing simultaneous read case " + label)
        print("ReaderDeadlines cascade maps to", label)


def check_read_publication(work, jar):
    check_model(work, jar, "ReadPublication", {"late": "Authorization", "revoke": "StableGrant",
                "chunkEnd": "Boundary", "reply": "Response", "reuse": "Reuse"})
    check_model(work, jar, "ReadPublication", {"revoke": None}, omit="StableGrant")


def check_reader_deadlines(work, jar):
    check_model(work, jar, "ReaderDeadlines", {"cascade": "Independent", "renew": "OriginalBudget",
                "extend": "OneGrace", "publish": "Publication", "blame": "Accounting"})
    check_model(work, jar, "ReaderDeadlines", {"cascade": None}, omit="Independent")


def check_slot_failure(work, jar):
    check_model(work, jar, "SlotFailure", {"late": "AtReport", "twice": "OnReturn",
                                          "escape": "deadlock", "propagate": "deadlock"})
    check_model(work, jar, "SlotFailure", {"late": None}, omit="AtReport")


def check_continue_pipeline(work, jar):
    check_model(work, jar, "ContinuePipeline", {
        "wait": "deadlock", "partial": "Granted", "duplicate": "Ordered",
        "short": "Boundary", "substitute": "Ordered", "earlyEOF": "Ordered",
    })
    # Reading only the status line can still produce exactly the expected
    # sequence of responses. Check the independent upload barrier as well.
    check_model(work, jar, "ContinuePipeline", {"partial": None}, omit="Granted")


def check_model(work, jar, name, faults, omit=None):
    shutil.copyfile(ROOT / f"tla/{name}.tla", work / f"{name}.tla")
    cfg = (ROOT / f"tla/{name}.cfg").read_text()
    if omit:
        if cfg.count(" " + omit) != 1:
            raise ValueError("missing invariant " + omit)
        cfg = cfg.replace(" " + omit, "")
    else:
        faults = {"none": None, **faults}
    for fault, prop in faults.items():
        (work / f"{name}.cfg").write_text(cfg.replace('"none"', f'"{fault}"'))
        result = subprocess.run(["java", f"-Djava.io.tmpdir={work}", "-Xmx192m", "-XX:+UseParallelGC", "-cp", str(jar),
                                 "tlc2.TLC", "-workers", "1", "-seed", "1", name],
                                cwd=work, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=90)
        expected = f"Invariant {prop} is violated" if prop else "No error has been found"
        if prop in ("Deadline", "Announce", "NoFlush", "Eligible"):
            expected = f"Action property {prop} is violated"
        if name == "Activation" and prop == "PreserveQueue":
            # Check that the control exercises a queued peer while the old POST
            # remains admitted and the supervisor still holds the listener.
            before, after = [dict(re.findall(r"(\w+) = (.+)", state))
                             for state in result.stdout.split("State ")[-2:]]
            if (before.get("peer") != '"queued"' or before.get("stopped") != "TRUE"
                    or after.get("peer") != '"reset"' or after.get("post") != '"granted"'
                    or after.get("listening") != "TRUE" or after.get("copies") != '{"host"}'):
                raise RuntimeError("unexpected queue loss trace\n" + result.stdout)
        if name == "ClosePolicy" and prop:
            from close_policy import schedules
            last = dict(re.findall(r"(\w+) = (.+)", result.stdout.split("State ")[-1]))
            method = last["intent"].strip('"')
            command = ("compat-" if last["compat"] == "TRUE" else "") + method
            case = last["scenario"].strip('"')
            if case == "closing":
                case = "200" if method == "connect" else "101"
            label = f"close.{command}.{case} width=1"
            row, = [r for r in schedules() if r[0] == label]
            if ((row[4] == "failed") != (last["result"] == '"owner"')
                    or (fault == "scope" and label != "close.compat-upgrade.101 width=1")):
                raise RuntimeError("unexpected close trace " + str(last))
            print("ClosePolicy", fault, "maps to", label)
        if name == "Forward" and prop:
            from forward import check_trace
            check_trace(fault, result.stdout.split("State ")[-1])
        if name == "Connect" and prop:
            from tunnel import cases
            last = dict(re.findall(r"(\w+) = (.+)", result.stdout.split("State ")[-1]))
            # Host is observable before any reply. For the other failures
            # match the model's final status, close flag and client policy.
            replay = next(c for c in cases() if c.destination == "origin.test:443" and
                          (fault == "default" or
                           (c.status == int(last["status"]) and not c.closing_hint and
                            c.closing == (last["closing"] == "TRUE") and
                            c.compat == (last["compat"] == "TRUE") and (fault != "early" or c.delay))))
            print("Connect", fault, "maps to", replay)
        if name == "EchoRelay" and prop == "Exact":
            from echo_relay import DATA, TRACES
            last = dict(re.findall(r"(\w+) = (.+)", result.stdout.split("State ")[-1]))
            output = "<<" + ", ".join(map(str, TRACES[fault])) + ">>"
            required = dict(sent=str(len(DATA)), forwarded=str(len(DATA)),
                            fin="TRUE", closed="TRUE", received=output)
            if fault != "repeat":
                required["policy"] = '"both"'
            if not required.items() <= last.items():
                raise RuntimeError("Unexpected echo counterexample " + str(last))
            print(name, fault, "replays after Upgrade with", output)
        if name == "Retirement" and prop:
            last = dict(re.findall(r"(\w+) = (.+)", result.stdout.split("State ")[-1]))
            expected_end = {
                "ignore": dict(sampled="TRUE", returned='"handoff"'),
                "absolute": dict(sampled="FALSE", cancelled="TRUE", returned='"handoff"'),
                "steal": dict(owner='"protocol"'),
                "early": dict(owner='"automatic"', cleanup='"pending"', phase='"done"'),
                "reset": dict(result='"read"', returned='"refused"'),
                "hide": dict(result='"refused"', cleanup='"error"', returned='"cleanup"'),
                "mask": dict(cleanup='"error"', returned='"cleanup"')
            }
            if not expected_end[fault].items() <= last.items():
                raise RuntimeError("Unexpected retirement counterexample " + str(last))
            if fault in ("reset", "hide"):
                from switch_failure import REFUSED, schedules
                prefix = b"HTTP" if fault == "reset" else REFUSED
                case, = [c for c in schedules() if c.op == "connect" and c.width == 1
                         and c.cut is None and c.reply == prefix]
                if last["result"] != f'"{case.expected}"':
                    raise RuntimeError("switch adapter disagrees with trace")
                print("Retirement", fault, "replays as", case.row().strip())
        if name == "DelayedDelivery" and prop:
            last = dict(re.findall(r"(\w+) = (.+)", result.stdout.split("State ")[-1]))
            if last.get("retired") != "TRUE" or last.get("fresh") != "TRUE":
                raise RuntimeError("Expected recovery on a fresh connection " + str(last))
            if fault in ("oldOnly", "newOnly", "fence"):
                if (last.get("tail") != '"delivered"' or last.get("replay") != "FALSE"
                        or last.get("observed") not in ('"old"', '"new"')
                        or (fault == "oldOnly" and last["observed"] != '"new"')
                        or (fault == "newOnly" and last["observed"] != '"old"')):
                    raise RuntimeError("Expected late dispatch without replay " + str(last))
                print(name, fault, "maps to the store replay for", last["observed"])
        if name == "PipelineWrite" and prop:
            from pipeline_write import HEAD, schedules
            last = dict(re.findall(r"(\w+) = (.+)", result.stdout.split("State ")[-1]))
            if fault == "reuse":
                if (last.get("accepted") != "1" or last.get("failed") != "TRUE"
                        or not any(c.cut == len(HEAD) for c in schedules())):
                    raise RuntimeError("Missing write boundary " + str(last))
                print(name, fault, "maps to a failed write after", len(HEAD), "bytes")
            else:
                stage = '"flush"' if fault == "lateWrite" else '"read"'
                if last.get("cancelled") != "TRUE" or last.get("phase") != stage:
                    raise RuntimeError("Unexpected late completion " + str(last))
                print(name, fault, "maps to the pending", fault[4:].lower(), "control")
        if name == "PipelineSwitch" and prop:
            from pipeline_handoff import schedules
            last = dict(re.findall(r"(\w+) = (.+)", result.stdout.split("State ")[-1]))
            case = {"extra": "surplus", "early": "switch-eof", "retire": "aligned"}[fault]
            examples = [row for row in schedules() if row.name == case]
            if (last.get("ending") != f'"{case}"' or last.get("delivered") != "2"
                    or {row.method for row in examples} != {"connect", "upgrade"}
                    or any(row.ready != (case != "surplus") for row in examples)):
                raise RuntimeError("Missing switch trace " + str(last))
            print(name, fault, "maps to", case, len(examples), "schedules")
        if name == "ClientPipeline" and prop:
            from pipeline import schedules
            last = dict(re.findall(r"(\w+) = (.+)", result.stdout.split("State ")[-1]))
            closing = int(last["closing"])
            case = ("hints" if last["hints"] == "TRUE" else
                    {1: "close-first", 2: "close-middle", 3: "close-last", 4: "coalesced"}[closing])
            if case not in {row.name for row in schedules()}:
                raise RuntimeError("Missing pipeline schedule " + case)
            if fault == "hint" and case != "hints" or fault == "short" and closing >= 3:
                raise RuntimeError("Unexpected pipeline trace " + str(last))
            if fault == "suffix" and int(last["consumed"]) >= int(last["relayed"]):
                raise RuntimeError("Missing read-ahead " + str(last))
            print(name, fault, "maps to", case)
        if name == "RequestEnd" and prop:
            from request_body import Case, TAIL, schedules
            last = dict(re.findall(r"(\w+) = (.+)", result.stdout.split("State ")[-1]))
            # The trace fixes the last event reached by the reader. The
            # adapter materializes that event as the final octet on TCP.
            zero = TAIL.index(b"0\r\n") + 3
            witness, case = {
                "partial": (("2", "1", '"reuse"'), Case("stop", False, False)),
                "wait": (("2", "1", '"pending"'), Case("stop", False, False)),
                "zero": (("5", "3", '"reuse"'), Case("drain", True, False, cut=zero)),
                "always": (("2", "2", '"close"'), Case("drain", False, False))
            }[fault]
            if (tuple(last.get(key) for key in ("last", "consumed", "result")) != witness
                    or last.get("closing") != "FALSE" or last.get("limit") != witness[1]
                    or case not in schedules()):
                raise RuntimeError("unmapped request trace\n" + result.stdout)
            print("RequestEnd", fault, "maps to", case)
        if name == "Switch" and fault == "discard" and prop:
            from handoff import schedules as handoffs
            last = dict(re.findall(r"(\w+) = (.+)", result.stdout.split("State ")[-1]))
            if any(last.get(k) != v for k, v in {
                    "kind": '"connect"', "reply": '"2xx"', "decision": '"switch"', "accepted": "TRUE",
                    "buffered": "4", "relayed": "4", "output": "<<>>"}.items()):
                raise RuntimeError("unexpected handoff trace\n" + result.stdout)
            [case] = [c for c in handoffs() if c[0] == "switch.discard"]
            image = b"HTTP/1.1 200 OK\r\n\r\n\x00\xff"
            if case[1:] != ("connect", len(image), image, "200", len(image), image[-2:]):
                raise RuntimeError("missing two-byte handoff replay")
            print("Switch discard trace maps to switch.discard, CONNECT with two buffered bytes")
        if name == "ClientEOF" and fault == "swallow" and prop:
            # The model starts after the head. Map its zero-content trace to
            # the actual final LF in the portable transport script.
            last = dict(re.findall(r"(\w+) = (.+)", result.stdout.split("State ")[-1]))
            if any(last.get(k) != v for k, v in {
                    "mode": '"eof"', "cut": "0", "read": "0", "ending": '"error"', "result": '"published"'}.items()):
                raise RuntimeError("unexpected read failure trace\n" + result.stdout)
            cases = json.loads((HERE / "cases.json").read_text())["cases"]
            case, = [c for c in cases if c["id"] == "eof.until-close"]
            head = case["head"].encode("latin1")
            from window import endings
            label = f"eof.until-close cut={len(head)} end=error width=1"
            row, = [(data, output) for key, data, output in endings() if key == label]
            if row != (f"GET 1 {head.hex()} error\n", f"failed - {len(head)} refused error"):
                raise RuntimeError("missing transport replay for " + label)
            print("ClientEOF swallow trace maps to", label)
        if name == "ReadShutdown" and prop:
            last = dict(re.findall(r"(\w+) = (.+)", result.stdout.split("State ")[-1]))
            phase, plan = (last[k].strip('"') for k in ("phase", "plan"))
            label = f"shutdown.{phase}.{plan}"
            cases = json.loads((HERE / "cases.json").read_text())["cases"]
            case, = [c for c in cases if c["id"] == label]
            if (phase != case["phase"] or plan == "finish" or case["expire"] != (plan == "expire")
                    or case.get("deadline", False) != (plan == "deadline")
                    or fault == "renew" and (plan != "deadline" or last["now"] != "2")):
                raise RuntimeError("unexpected read shutdown trace " + str(last))
            print("ReadShutdown", fault, "maps to", label)
        if name == "ReadPublication" and prop == "StableGrant":
            states = [dict(re.findall(r"(\w+) = (.+)", state))
                      for state in result.stdout.split("State ")[1:]]
            # The caller cancels from GetSpan, before the read returns its count.
            if ([s["phase"] for s in states] != ['"ready"', '"granted"', '"access"', '"access"', '"read"']
                    or states[2]["cancelAt"] != '"none"' or states[3]["cancelAt"] != '"access"'
                    or states[-1]["touched"] != "TRUE" or states[-1]["result"] != '"denied"'):
                raise RuntimeError("Unexpected revoked grant trace " + str(states))
            cut = {'"fixed"': "Fixed", '"chunk"': "Chunk"}[states[-1]["cut"]]
            print("ReadPublication revoke maps to read-publication", cut, "inline and split Destination")
        if name == "ReaderDeadlines" and prop == "Independent":
            check_cascade_trace(result.stdout)
        if name == "Writers" and prop == "Independent":
            # Keep the first model counterexample executable on real sockets.
            states = result.stdout.split("State ")[1:]
            cases = json.loads((HERE / "cases.json").read_text())["cases"]
            mixed, = [c for c in cases if c["id"] == "shutdown.mixed.expire"]
            expected_reader = "{" + str(mixed["resume"][0]) + "}"
            witness = dict(re.findall(r"(\w+) = (.+)", states[-1])) if states else {}
            if len(states) != 2 or any(witness.get(k) != v for k, v in {
                    "reading": expected_reader, "sent": "{}", "cancelled": "{}", "ticks": "0"}.items()):
                raise RuntimeError("mixed shutdown case diverged from TLC trace\n" + result.stdout)
            print("Writers serial trace starts shutdown.mixed.expire with reader", expected_reader)
        if prop == "deadlock":
            expected = "Deadlock reached"
            last = dict(re.findall(r"(\w+) = (.+)", result.stdout.split("State ")[-1]))
            if name == "EchoRelay":
                valid = (last.get("forwarded") == "2" and last.get("echoed") == "0"
                         and last.get("fin") == "FALSE" and last.get("closed") == "FALSE")
            elif name == "ContinuePipeline":
                from test_continue_pipeline import replay_wait
                valid = (last.get("expect") == "TRUE" and last.get("stage") == '"grant"'
                         and last.get("queued") == last.get("delivered") == last.get("consumed") == "1"
                         and last.get("seen") == "0" and last.get("wire") == "<<>>")
                if valid:
                    replay_wait(last["encoding"].strip('"'), last["app"].strip('"'))
            elif name == "ClientPipeline":
                valid = last.get("sent") == "1" and last.get("forwarded") == "1" and last.get("produced") == "0"
            elif name == "RequestEnd":
                valid = last.get("stop") == "TRUE" and last.get("sent") == "1"
            elif name == "ClientEOF":
                valid = (last.get("mode") == '"closing"' and last.get("read") == "2"
                         and last.get("ending") == '"open"' and last.get("result") == '"pending"')
            elif name == "Dispatch":
                phase, free = ('"probe"', "1") if fault == "inline" else ('"waiting"', "0")
                valid = (last.get("phase") == phase and last.get("free") == free
                         and last.get("far") == "TRUE" and last.get("released") == "FALSE")
            elif name == "Activation":
                # The old server waits for its POST body. The client wants the
                # GET reply first, but the new server waits for the old one.
                valid = (last.get("hold") == "TRUE" and last.get("post") == '"granted"'
                         and last.get("peer") == '"queued"' and last.get("copies") == '{"host"}'
                         and last.get("stopped") == "TRUE" and last.get("listening") == "TRUE")
            elif name == "Startup":
                # The native replay denies the second worker stack while
                # the first child is waiting at the readiness gate.
                valid = (last["phase"] == '"joining"' and last["locked"] == "TRUE"
                         and last["launched"] == "1" and last["monitoring"] == "FALSE"
                         and last["entered"] == last["exited"] == last["joined"] == "{}")
                if valid:
                    print("Startup hold maps to second launch failure", last["mode"])
            elif name == "SlotFailure":
                # A queued peer cannot pass three held uploads. The fourth
                # slot was lost before the first report or when it threw.
                valid = (last["phase"] == '"lost"' and last["queued"] == "TRUE"
                         and last["served"] == "0" and last["free"] == "3"
                         and last["reports"] == ("0" if fault == "escape" else "1"))
                if valid:
                    print("SlotFailure", fault, "maps to check-slot-loss.py after /fail/1")
            elif name == "Recovery":
                from run import recovery_schedules
                # TLC chooses either writer. Both orders must be replayable with
                # two disconnects and no resumed read on the other connection.
                slots = int(last["limit"])
                first = {"{1}": 0, "{2}": 1}.get(last["dropped"])
                valid = (last["cleaned"] == last["dropped"] and last["probes"] == "1"
                         and last["released"] == last["admitted"] == last["replied"] == "{}"
                         and (first, (False, False)) in recovery_schedules(slots))
                if valid:
                    print("Recovery leak maps to pressure.progress, first disconnect", first + 1)
            elif name == "Pressure":
                witness = ({"slow": '"paused"', "fast": "0", "sent": "1", "taken": "0"} if fault == "serial"
                           else {"slow": '"aborted"', "fast": "2", "free": "FALSE", "fresh": "FALSE"})
                valid = all(last.get(k) == v for k, v in witness.items())
            else:
                valid = (last.get("reply") == "413" and last.get("stopped") == "FALSE"
                         and (last.get("seen") == "413") == (fault == "late"))
            if not valid:
                raise RuntimeError("unexpected deadlock trace\n" + result.stdout)
        if (result.returncode == 0) != (prop is None) or expected not in result.stdout:
            raise RuntimeError(result.stdout)
        print(name, fault, "without " + omit if omit else "full", expected)
        # Long runs can print intermediate queue sizes before the final count.
        print(next(line for line in reversed(result.stdout.splitlines()) if "distinct states found" in line))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export", type=Path, help="create a new self-contained source zip")
    parser.add_argument("--lean", action="store_true", help="check portable Lean modules and the sample adapter")
    parser.add_argument("--adapter", type=Path, help="check a local Lean implementation of the adapter contract")
    parser.add_argument("--client-adapter", type=Path, help="check a local Lean model of client reuse")
    parser.add_argument("--reuse-adapter", type=Path, help="check a local post-framing reuse decision")
    parser.add_argument("--server-handoff-adapter", type=Path, help="check a server eligibility decision")
    parser.add_argument("--upgrade-adapter", type=Path, help="check a per-field Upgrade reader for both roles")
    parser.add_argument("--handoff-adapter", type=Path, help="check a local CONNECT and Upgrade decision")
    parser.add_argument("--upload-adapter", type=Path, help="check a local Lean model of stopping an upload")
    parser.add_argument("--continue-adapter", type=Path, help="check a local Lean model of Expect decisions")
    parser.add_argument("--pressure-adapter", type=Path, help="check a local model of independent dispatch")
    parser.add_argument("--shutdown-adapter", type=Path, help="check a local model of graceful stop")
    parser.add_argument("--shutdown-action", type=Path, help="check a local model of the per-slot stop decision")
    parser.add_argument("--tlc", type=Path, help="run the models and their controls with this tla2tools.jar")
    args = parser.parse_args()
    if not any(vars(args).values()):
        parser.error("select a check or --export")
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        if any((args.lean, args.adapter, args.client_adapter, args.reuse_adapter, args.upload_adapter, args.handoff_adapter,
                args.server_handoff_adapter, args.upgrade_adapter, args.continue_adapter, args.pressure_adapter, args.shutdown_adapter, args.shutdown_action)):
            proofs(work, args.adapter or HERE / "Adapter.lean", args.client_adapter or HERE / "ClientAdapter.lean",
                   args.reuse_adapter or HERE / "ReuseAdapter.lean",
                   args.upload_adapter or HERE / "UploadAdapter.lean",
                   args.continue_adapter or HERE / "ContinueAdapter.lean",
                   args.pressure_adapter or HERE / "PressureAdapter.lean",
                   args.shutdown_adapter or HERE / "ShutdownAdapter.lean",
                   args.shutdown_action or HERE / "ShutdownAction.lean",
                   args.handoff_adapter or HERE / "HandoffAdapter.lean",
                   args.server_handoff_adapter or HERE / "ServerHandoffAdapter.lean",
                   args.upgrade_adapter or HERE / "UpgradeAdapter.lean")
        if args.lean or args.upgrade_adapter:
            handoff_oracle(work)
        if args.lean:
            eof_oracle(work)
            client_control(work)
        if args.tlc:
            model(work, args.tlc.resolve())
    if args.export:
        export(args.export)
