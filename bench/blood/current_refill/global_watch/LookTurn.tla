----------------------------- MODULE LookTurn -----------------------------
EXTENDS Naturals
CONSTANT Mode
VARIABLES n, turn, holder, phase, tag, sent, received, observed, result
vars == <<n, turn, holder, phase, tag, sent, received, observed, result>>

\* One watch. Holder 0 means published. Worker 1 opens and publishes
\* at n=1, retakes and sets aside after popping slow work at n=2.
\* A pending send keeps only the tag. Overapproximate delay by allowing
\* either 1 or 2 to race while pending. Worker 3 waits without a watch.
\* n counts publications independently of the instrumented turn.
Init == /\ n = 0 /\ turn = 0 /\ holder = 1 /\ phase = "start"
        /\ tag = 0 /\ sent = 0 /\ received = 0 /\ observed = 0 /\ result = ""

Publish ==
    /\ holder # 0 /\ n < 4
    /\ n' = n+1 /\ holder' = 0
    /\ turn' = IF Mode = "skip" /\ n = 2 THEN turn ELSE turn+1
    /\ tag' = IF n = 1 THEN turn' ELSE tag
    /\ phase' = IF n = 1 THEN "pending" ELSE phase
    /\ UNCHANGED <<sent, received, observed, result>>
Retake(i) ==
    /\ holder = 0 /\ (n # 1 \/ i = 1)
    /\ holder' = i
    /\ UNCHANGED <<n, turn, phase, tag, sent, received, observed, result>>
Send ==
    /\ phase = "pending" /\ phase' = "queued" /\ sent' = n
    /\ tag' = IF Mode = "retag" THEN turn ELSE tag
    /\ UNCHANGED <<n, turn, holder, received, observed, result>>

\* Active take_job consumes without attempting a new take_up.
Drain ==
    /\ phase = "queued" /\ holder # 0 /\ phase' = "done"
    /\ result' = IF Mode = "credit" THEN "same" ELSE "drained"
    /\ UNCHANGED <<n, turn, holder, tag, sent, received, observed>>
Receive ==
    /\ phase = "queued" /\ phase' = "retry" /\ received' = n
    /\ UNCHANGED <<n, turn, holder, tag, sent, observed, result>>
Try ==
    /\ phase = "retry" /\ phase' = "done"
    /\ observed' = IF holder = 0 \/ Mode = "phantom" THEN turn ELSE 0
    /\ holder' = IF holder = 0 THEN 3 ELSE holder
    /\ result' = IF observed' = 0 THEN "none"
                 ELSE IF observed' = tag \/ Mode = "stale" THEN "same" ELSE "newer"
    /\ UNCHANGED <<n, turn, tag, sent, received>>

Next == IF phase = "done" THEN UNCHANGED vars ELSE
            Publish \/ Retake(1) \/ Retake(2) \/ Send \/ Drain \/ Receive \/ Try
Goal ==
    /\ turn = n /\ (n >= 2 => tag = 2)
    /\ phase = "done" =>
        IF received = 0 THEN result = "drained" /\ holder \in 1..2 /\ observed = 0
        ELSE IF holder # 3 THEN result = "none" /\ observed = 0
        ELSE observed = n /\ result = (IF n = 2 THEN "same" ELSE "newer")
    \* Reachability only, no scheduling or signal-delivery guarantee.
    /\ Mode = "same" => result # "same"
    /\ Mode = "held" => ~(result = "none" /\ holder = 1)
    /\ Mode = "owner" => result # "drained"
    /\ Mode = "before" => ~(result = "newer" /\ sent = 3)
    /\ Mode = "after" => ~(result = "newer" /\ received = 2 /\ n = 3)
=============================================================================
