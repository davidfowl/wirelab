---------------------------- MODULE Visibility ----------------------------
EXTENDS Naturals, Sequences
\* One conformance/shutdown.py mixed_report window. After "draining" the
\* reader resumes 2. Only after reading "written 2" can it resume 3.
\* A paused writer (including 1) may publish an interruption first.
VARIABLES reader, remaining, lines, partial, first, arrival, cut, low, high, seen
pipe == <<remaining, lines, partial>>
truth == <<first, arrival>>
client == <<cut, low, high, seen>>
vars == <<reader, pipe, truth, client>>

Init == /\ reader \in {2,3}
        /\ remaining = IF reader = 2 THEN {1,2,3} ELSE {1,3}
        /\ lines = <<>> /\ partial = 0 /\ first = 0 /\ arrival = 0
        /\ cut = 0 /\ low = 0 /\ high = 10 /\ seen = 0

\* One first byte, then the remaining bytes through LF, per writer.
\* No interleaving of lines. Initial bytes can predate the first sample.
Queued == lines # <<>> \/ partial # 0
Begin == /\ partial = 0 /\ partial' \in remaining
         /\ remaining' = remaining \ {partial'} /\ lines' = lines
         /\ IF Queued THEN UNCHANGED truth ELSE first' = partial' /\ arrival' = cut
         /\ UNCHANGED <<reader, client>>
Complete == /\ partial # 0 /\ lines' = Append(lines, partial) /\ partial' = 0
            /\ UNCHANGED <<reader, remaining, truth, client>>

\* cut counts client events already passed. Half, last byte and EOF each
\* have three events: enter the probe, inspect occupancy, leave the probe.
\* Writers may run between any two events. Inspecting never consumes.
Probe == /\ cut < 9 /\ cut' = cut + 1
         /\ low' = IF cut % 3 = 1 /\ ~Queued THEN cut ELSE low
         /\ high' = IF cut % 3 = 1 /\ Queued /\ high = 10 THEN cut + 2 ELSE high
         /\ UNCHANGED <<reader, pipe, truth, seen>>

\* Collapse control_line to selecting the next complete line. Later bytes
\* cannot change its identity. No competing reader or user-space read-ahead.
Read == /\ cut = 9 /\ lines # <<>> /\ seen' = Head(lines) /\ lines' = Tail(lines)
        /\ UNCHANGED <<reader, remaining, partial, truth, cut, low, high>>

Step == seen = 0 /\ (Begin \/ Complete \/ Probe \/ Read)
Next == Step \/ (seen # 0 /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Step)
Progress == <>(seen # 0)

\* Before first probe is bucket 0. After final probe is bucket 9.
\* Bounds apply to the first byte of the next observed line only.
Bounds == first # 0 => low <= arrival /\ arrival < high
FIFO == seen # 0 => seen = first
\* False claims, each checked separately.
TwoBeforeThree == ~(reader = 2 /\ high = 3 /\ seen = 3)
EofHasReport == cut = 9 => first # 0
EmptyThroughReturn == low > 0 /\ first # 0 => arrival >= low + 2
PendingAtEntry == high < 10 => arrival < high - 2
=============================================================================
