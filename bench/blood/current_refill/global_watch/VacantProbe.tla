---------------------------- MODULE VacantProbe ----------------------------
EXTENDS Naturals
CONSTANT Mode
VARIABLES gate, phase, left, wake, full, attempts, outcome, now, deadline, crowded, poll
vars == <<gate, phase, left, wake, full, attempts, outcome, now, deadline, crowded, poll>>

\* One formerly crowded, open, active watch. Two original occupants can
\* depart. A single filler. Lean covers the other predicate combinations.
\* No pressure retirement in this turn. Abstract times in ms: now=10,
\* older deadline=50, after probe now=12, new guest deadline=17.
Init ==
    /\ gate \in {"normal","ahead","paid","delay"}
    /\ phase = "start" /\ left = 0 /\ wake = "none" /\ full = TRUE
    /\ attempts = 0 /\ outcome = "skip" /\ now = 10 /\ deadline = 50
    /\ crowded = TRUE /\ poll = ""
Filled == outcome = "won" \/ (Mode = "bypass" /\ outcome = "reserved")
Vacant == left > (IF Filled THEN 1 ELSE 0)

\* The waiting flag is visible before check_clock. A transition out
\* of full owes a wake, possibly delivered before entering poll.
Leave ==
    /\ left < 2 /\ left' = left+1
    /\ wake' = IF ~Vacant /\ phase # "start" /\ Mode # "silent" THEN "owed" ELSE wake
    /\ UNCHANGED <<gate, phase, full, attempts, outcome, now, deadline, crowded, poll>>
Ring ==
    /\ wake = "owed" /\ wake' = "sticky"
    /\ UNCHANGED <<gate, phase, left, full, attempts, outcome, now, deadline, crowded, poll>>
Arm == /\ phase = "start" /\ phase' = "waiting"
       /\ UNCHANGED <<gate, left, wake, full, attempts, outcome, now, deadline, crowded, poll>>
Check ==
    /\ phase = "waiting" /\ full' = ~Vacant
    /\ phase' = IF Vacant /\ (gate \in {"normal","paid"} \/ Mode = gate)
                THEN "probe" ELSE "sample"
    /\ UNCHANGED <<gate, left, wake, attempts, outcome, now, deadline, crowded, poll>>

\* The held reservation at may_take vetoes any socket accept. Otherwise
\* a guarded pop with nonblocking accept either fills one place or returns
\* it. Error schedules backoff. WouldBlock leaves ordinary relisten.
Probe ==
    /\ phase = "probe"
    /\ outcome' \in {"reserved","empty","error","won"}
    /\ attempts' = IF Mode = "batch" THEN 2 ELSE 1
    /\ phase' = "refresh"
    /\ UNCHANGED <<gate, left, wake, full, now, deadline, crowded, poll>>
Refresh ==
    /\ phase = "refresh" /\ phase' = "sample"
    /\ deadline' = IF Filled /\ Mode # "deadline" THEN 17 ELSE deadline
    /\ now' = IF Mode = "clock" THEN now ELSE 12
    /\ UNCHANGED <<gate, left, wake, full, attempts, outcome, crowded, poll>>
Sample ==
    /\ phase = "sample" /\ phase' = "listen"
    /\ crowded' = IF Mode = "old" THEN full ELSE ~Vacant
    /\ UNCHANGED <<gate, left, wake, full, attempts, outcome, now, deadline, poll>>
Backoff == gate = "delay" \/ outcome = "error"
Listen ==
    /\ phase = "listen" /\ phase' = "wait"
    /\ poll' \in IF crowded THEN {"off"}
                 ELSE IF Backoff THEN {"timer"}
                 ELSE IF Mode = "lost" /\ outcome = "empty" THEN {"off"}
                 ELSE {"listen","timer"}
    /\ wake' = IF Mode = "forget" /\ wake = "sticky" THEN "none" ELSE wake
    /\ UNCHANGED <<gate, left, full, attempts, outcome, now, deadline, crowded>>
Next == Leave \/ Ring \/ Arm \/ Check \/ Probe \/ Refresh \/ Sample \/ Listen \/ UNCHANGED vars
Goal ==
    /\ attempts <= 1
    /\ outcome = "reserved" => ~Filled
    /\ phase \in {"sample","listen","wait"} =>
        /\ (attempts = 1) = (~full /\ gate \in {"normal","paid"})
        /\ (Filled => deadline - now = 5)
    /\ phase \in {"listen","wait"} /\ ~Vacant => crowded
    /\ phase = "wait" =>
        /\ (Vacant => poll \in {"listen","timer"} \/ wake # "none")
        /\ (~crowded /\ Backoff => poll = "timer")
        /\ (crowded => poll = "off")
    /\ Mode = "success" => ~(phase = "wait" /\ Filled /\ crowded /\ gate = "paid")
    /\ Mode = "more" => ~(Filled /\ left = 2 /\ poll = "listen")
    /\ Mode = "retry" => ~(outcome = "error" /\ poll = "timer")
    /\ Mode = "veto" => ~(outcome = "reserved" /\ poll = "listen")
    /\ Mode = "fallback" => ~(outcome = "empty" /\ poll = "listen")
    /\ Mode = "late" => ~(poll = "off" /\ full /\ Vacant /\ wake = "sticky")
=============================================================================
