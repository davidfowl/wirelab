--------------------------- MODULE TimedContinue ---------------------------
EXTENDS Naturals, Sequences
CONSTANTS Fault, Budget, Delay
VARIABLES replies, partial, elapsed, remaining, starts, cause, done
vars == <<replies,partial,elapsed,remaining,starts,cause,done>>

\* A 200 waits for the upload. A refusal can arrive at any point.
Init ==
    /\ replies \in {<<200>>, <<417>>, <<103,417>>, <<103,200>>,
                   <<100,100,200>>, <<103,100,200>>, <<103,103,100,200>>}
    /\ partial = FALSE /\ elapsed = 0 /\ remaining = Budget
    /\ starts = 0 /\ cause = 0 /\ done = FALSE

Tick ==
    /\ starts = 0 /\ elapsed < Delay
    /\ elapsed' = elapsed + 1
    /\ UNCHANGED <<replies,partial,remaining,starts,cause,done>>
Timeout ==
    /\ starts = 0 /\ elapsed = Delay /\ (~partial \/ Fault = "partial")
    /\ starts' = 1 /\ cause' = IF partial THEN 1 ELSE 2
    /\ UNCHANGED <<replies,partial,elapsed,remaining,done>>
Begin ==
    /\ ~partial /\ (Head(replies) # 200 \/ starts > 0)
    /\ partial' = TRUE
    /\ UNCHANGED <<replies,elapsed,remaining,starts,cause,done>>
Finish ==
    LET status == Head(replies)
        info == status < 200
        grant == status = 100 \/ (Fault = "hint" /\ status = 103)
        send == grant /\ remaining > 0 /\ (starts = 0 \/ Fault = "twice")
    IN  /\ partial /\ partial' = FALSE
        /\ starts' = IF send THEN starts + 1 ELSE starts
        /\ cause' = IF send THEN status ELSE cause
        /\ replies' = Tail(replies)
        /\ remaining' = IF info /\ remaining > 0 THEN remaining - 1 ELSE remaining
        /\ elapsed' = IF Fault = "reset" /\ status = 103 THEN 0 ELSE elapsed
        /\ done' = (~info \/ remaining = 0)

Work == ~done /\ (Tick \/ Timeout \/ Begin \/ Finish)
Next == Work \/ (done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)
Once == starts <= 1
NoPartial == cause # 1
NoHint == cause # 103
Deadline == [][elapsed' >= elapsed]_vars
Progress == <>done
=============================================================================
