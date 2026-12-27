---------------------------- MODULE Delayed ----------------------------
EXTENDS Naturals

\* Each tick is 50 ms. One idle peer since 0 and one move at 500 ms.
\* The oldest peer stays the same, the queue and pressure persist.
CONSTANT Rule, Fault
VARIABLES now, due, notice, send, started, result
vars == <<now, due, notice, send, started, result>>
Init == /\ now = 10 /\ due \in {10,11} /\ notice = FALSE
        /\ send \in {17,19,25,100} /\ started = FALSE /\ result = "pending"
Eligible == now >= 12 /\ (Rule = "floor" \/ now >= 18)
\* On a tick with both events, either the scan or the send can win.
Write == /\ ~started /\ now = send /\ started' = TRUE
         /\ UNCHANGED <<now,due,notice,result,send>>
Serve == /\ started /\ result' = "served"
         /\ UNCHANGED <<now,due,notice,send,started>>
Scan == /\ due = now
        /\ IF Eligible /\ notice
              THEN /\ result' = IF started /\ Fault # "skip" THEN "served" ELSE "closed"
                   /\ UNCHANGED <<due,notice>>
              ELSE /\ notice' = Eligible
                   /\ due' = now + (IF Eligible THEN 1 ELSE 2)
                   /\ UNCHANGED result
        /\ UNCHANGED <<now,send,started>>
Tick == /\ due > now /\ (now # send \/ started)
        /\ now' = now + 1 /\ UNCHANGED <<due,notice,send,started,result>>
Step == /\ result = "pending" /\ (Write \/ Serve \/ Scan \/ Tick)
End == result # "pending"
Spec == Init /\ [][Step \/ (End /\ UNCHANGED vars)]_vars /\ WF_vars(Step)
Safe == result = "closed" => ~started
Return == End /\ send = 17 => result = "served"
Late == End /\ send = 25 => result = "served"
Bound == now <= 20
Progress == <>End
========================================================================
