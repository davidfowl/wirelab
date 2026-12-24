--------------------------- MODULE ReadShutdown ---------------------------
EXTENDS Naturals
CONSTANT Fault
VARIABLES phase, plan, host, now, bodyEnd, progress, read, sent
vars == <<phase, plan, host, now, bodyEnd, progress, read, sent>>

\* Application has already consumed one byte. For the body-first case
\* one of two ticks has elapsed before the stop and the peer made progress.
Age == IF plan = "deadline" THEN 1 ELSE 0
Limit == IF plan = "deadline" THEN 2 ELSE 4
Grace == IF plan = "expire" THEN 2 ELSE 3
Init == /\ phase \in {"read", "trailers"}
        /\ plan \in {"finish", "deadline", "expire"}
        /\ host = "open" /\ now = 0 /\ bodyEnd = Limit - Age
        /\ progress = (plan = "deadline")
        /\ read = "pending" /\ sent = FALSE
Stop == /\ host = "open" /\ host' = "draining"
        /\ bodyEnd' = IF Fault = "renew" THEN Limit ELSE bodyEnd
        /\ UNCHANGED <<phase, plan, now, progress, read, sent>>
Waiting == read = "pending" /\ now < bodyEnd /\ now < Grace
Tick == /\ Waiting /\ plan # "finish" /\ now' = now + 1
        /\ UNCHANGED <<phase, plan, host, bodyEnd, progress, read, sent>>
Peer == /\ Waiting /\ ~progress /\ progress' = TRUE
        /\ UNCHANGED <<phase, plan, host, now, bodyEnd, read, sent>>
ReadEnd == /\ Waiting /\ progress /\ plan = "finish"
           /\ read' = "complete"
           /\ UNCHANGED <<phase, plan, host, now, bodyEnd, progress, sent>>
Fail == /\ read = "pending" /\ ~Waiting /\ read' = "failed"
        /\ UNCHANGED <<phase, plan, host, now, bodyEnd, progress, sent>>
\* The handler tries to respond successfully even after failure.
Return == /\ read # "pending"
          /\ sent' = (read = "complete" \/ Fault = "publish")
          /\ host' = IF now >= Grace \/ (Fault = "blame" /\ read = "failed")
                     THEN "TimedOut" ELSE "Drained"
          /\ UNCHANGED <<phase, plan, now, bodyEnd, progress, read>>
Done == host \in {"Drained", "TimedOut"}
Work == Stop \/ (host = "draining" /\ (Tick \/ Peer \/ ReadEnd \/ Fail \/ Return))
Next == Work \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)

OriginalBudget == Age + now <= Limit
Publication == Done => (sent = (read = "complete"))
Accounting == Done => ((host = "TimedOut") = (now >= Grace))
Outcome == Done => ((read = "complete") = (plan = "finish"))
Progress == <>Done
=============================================================================
