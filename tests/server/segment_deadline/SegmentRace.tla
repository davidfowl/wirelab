--------------------------- MODULE SegmentRace ---------------------------
EXTENDS Naturals
CONSTANT Fault
VARIABLES pc, now, stopped, sampled, cancelled, accepted, continued
vars == <<pc, now, stopped, sampled, cancelled, accepted, continued>>

\* One nonempty segment, admitted on time. Its final bytes have been
\* accepted. 0, 1 and 2 stand for before, at and after the deadline.
Init == /\ pc = "sent" /\ now = 0 /\ stopped = FALSE
        /\ sampled = 0 /\ cancelled = FALSE /\ accepted = FALSE /\ continued = FALSE
Tick == /\ now < 2 /\ now' = now + 1
        /\ UNCHANGED <<pc, stopped, sampled, cancelled, accepted, continued>>
Stop == /\ ~stopped /\ stopped' = TRUE
        /\ UNCHANGED <<pc, now, sampled, cancelled, accepted, continued>>
Clock == /\ pc = "sent" /\ sampled' = now
         /\ pc' = IF Fault = "old" \/ now = 0 \/ (Fault = "strict" /\ now = 1)
                   THEN "poll" ELSE "exchange"
         /\ UNCHANGED <<now, stopped, cancelled, accepted, continued>>
Poll == /\ pc = "poll" /\ cancelled' = stopped
        /\ accepted' = (Fault \in {"old", "omitStop"} \/ ~stopped)
        /\ pc' = "exchange"
        /\ UNCHANGED <<now, stopped, sampled, continued>>
\* Producer returns true even on failure. Model only the two later
\* checks before tail transmission, assuming no other failure.
Recheck == /\ pc = "exchange"
           /\ pc' = IF accepted /\ now = 0 THEN "lastPoll" ELSE "done"
           /\ UNCHANGED <<now, stopped, sampled, cancelled, accepted, continued>>
Finish == /\ pc = "lastPoll" /\ pc' = "done"
          /\ continued' = ~stopped
          /\ UNCHANGED <<now, stopped, sampled, cancelled, accepted>>
Worker == Clock \/ Poll \/ Recheck \/ Finish
Next == Worker \/ Tick \/ Stop \/ (pc = "done" /\ UNCHANGED vars)
Base == Init /\ [][Next]_vars
Spec == Base /\ WF_vars(Worker)
Progress == <>(pc = "done")
Sampled == pc \in {"exchange", "lastPoll", "done"} => (accepted = (sampled = 0 /\ ~cancelled))
Gate == continued => (sampled = 0 /\ ~cancelled)
\* Deliberately too strong. Freeze the check at the exchange gate.
NoLateStop == pc = "done" /\ accepted /\ now = 0 => continued
NoLateTick == pc = "done" /\ accepted /\ ~stopped => continued
=========================================================================
