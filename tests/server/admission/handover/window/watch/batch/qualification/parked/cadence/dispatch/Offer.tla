----------------------------- MODULE Offer -----------------------------
EXTENDS Integers

CONSTANT Fault
VARIABLES phase, ready, seen, balance, waiters, report, changed, seated, queued, stale
vars == <<phase, ready, seen, balance, waiters, report, changed, seated, queued, stale>>
Init == /\ phase = "sample" /\ ready \in BOOLEAN /\ seen = 0
        /\ waiters \in 0..2 /\ report \in 0..1 /\ balance = waiters - report
        /\ changed = FALSE /\ seated = FALSE /\ queued = FALSE /\ stale = FALSE
Sample == /\ phase = "sample" /\ seen' = balance /\ phase' = "offer"
          /\ UNCHANGED <<ready,balance,waiters,report,changed,seated,queued,stale>>
\* One racing worker or report between the sample and publication.
Race == /\ phase \in {"offer","claimed"} /\ ~changed /\ changed' = TRUE
        /\ \/ /\ waiters' = waiters + 1 /\ report' = report /\ balance' = balance + 1
           \/ /\ report' = report + 1 /\ waiters' = waiters /\ balance' = balance - 1
        /\ UNCHANGED <<phase,ready,seen,seated,queued,stale>>
Offer == /\ phase = "offer"
         /\ LET win == ready /\ seen > 0 /\ (balance = seen \/ Fault = "stale")
            IN /\ phase' = IF win THEN "claimed" ELSE "done"
               /\ balance' = IF win THEN balance - 1 ELSE balance
               /\ seated' = ~win
               /\ stale' = (win /\ balance # seen)
         /\ UNCHANGED <<ready,seen,waiters,report,changed,queued>>
Send == /\ phase = "claimed" /\ phase' = "sent" /\ queued' = TRUE
        /\ seated' = (Fault = "double")
        /\ UNCHANGED <<ready,seen,balance,waiters,report,changed,stale>>
Reject == /\ phase = "claimed" /\ phase' = "done" /\ seated' = TRUE
          /\ balance' = IF Fault = "refund" THEN balance ELSE balance + 1
          /\ UNCHANGED <<ready,seen,waiters,report,changed,queued,stale>>
Take == /\ phase = "sent" /\ phase' = "worker" /\ queued' = FALSE
        /\ \/ /\ balance' = balance + 1 /\ UNCHANGED waiters
           \/ /\ waiters > 0 /\ waiters' = waiters - 1 /\ UNCHANGED balance
        /\ UNCHANGED <<ready,seen,report,changed,seated,stale>>
End == phase \in {"worker","done"}
Advance == Sample \/ Offer \/ Send \/ Reject \/ Take
Next == Race \/ Advance \/ (End /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Advance)
Safe == /\ ~stale
        /\ seated = (phase = "done") /\ queued = (phase = "sent")
        /\ balance = waiters - report - (IF phase = "claimed" \/ queued THEN 1 ELSE 0)
Progress == <>End
=========================================================================
