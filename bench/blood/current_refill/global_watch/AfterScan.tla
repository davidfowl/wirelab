---------------------------- MODULE AfterScan ----------------------------
CONSTANT Mode
VARIABLES phase, pending, vacant, scannedFull, observed, result
vars == <<phase, pending, vacant, scannedFull, observed, result>>

\* Restrict attention to one reserved guest and a single rival
\* departure. The owner samples the socket outside the directory lock.
Init == /\ phase = "first" /\ pending = FALSE /\ vacant = FALSE
        /\ scannedFull = FALSE /\ observed = FALSE /\ result = "none"

Arrive == /\ ~pending /\ pending' = TRUE
          /\ UNCHANGED <<phase, vacant, scannedFull, observed, result>>
Depart == /\ ~vacant /\ vacant' = TRUE
          /\ UNCHANGED <<phase, pending, scannedFull, observed, result>>

First == /\ phase = "first" /\ observed' = pending
         /\ phase' = IF pending THEN "done" ELSE "scan"
         /\ result' = IF pending THEN "dispatch" ELSE "none"
         /\ UNCHANGED <<pending, vacant, scannedFull>>

Scan == /\ phase = "scan" /\ scannedFull' = ~vacant
        /\ phase' = IF vacant THEN "done" ELSE "second"
        /\ result' = IF vacant THEN "restore" ELSE "none"
        /\ UNCHANGED <<pending, vacant, observed>>

Second == /\ phase = "second" /\ observed' = pending
          /\ phase' = IF pending /\ Mode # "omit" THEN "done" ELSE "close"
          /\ result' = IF phase' = "done" THEN "dispatch" ELSE "none"
          /\ UNCHANGED <<pending, vacant, scannedFull>>

Close == /\ phase = "close" /\ phase' = "done" /\ result' = "retire"
         /\ UNCHANGED <<pending, vacant, scannedFull, observed>>

Next == Arrive \/ Depart \/ First \/ Scan \/ Second \/ Close \/ UNCHANGED vars

Goal == /\ (phase = "done" => result =
               (IF observed THEN "dispatch" ELSE IF scannedFull THEN "retire" ELSE "restore"))
        /\ (Mode = "saved" => ~(result = "dispatch" /\ scannedFull))
        \* The check does not exclude an arrival between Second and Close.
        /\ (Mode = "later" => ~(phase = "close" /\ pending /\ ~observed))
=========================================================================
