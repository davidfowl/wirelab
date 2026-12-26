--------------------------- MODULE Followers ---------------------------
EXTENDS FirstAccept
VARIABLES posted, during, serving, cancelled
extra == <<posted, during, serving, cancelled>>
allVars == <<vars, extra>>

Start == Init /\ posted = FALSE /\ during = FALSE /\ serving = FALSE /\ cancelled = FALSE
SignalFirst == First /\ UNCHANGED extra

\* Only success queues the publisher. First.SetResult must have returned.
Post == /\ Len(signals) = 1 /\ ~onStack /\ ~posted
        /\ pool \/ Fault = "rollback"
        /\ posted' = TRUE /\ UNCHANGED <<vars, during, serving, cancelled>>

\* Hold the first accept or application indefinitely in the dependency
\* controls. No stop is needed to expose either wait.
Broadcast == IF Fault = "wrong" /\ cancelled
             THEN /\ Len(signals) = 1 /\ signals' = <<TRUE, FALSE>>
                  /\ UNCHANGED <<registered, pool, stopped, onStack, phase>>
             ELSE Second
Publish == /\ Broadcast /\ (pool => posted)
           /\ ~(pool /\ Fault = "peer" /\ phase[1] = "pending")
           /\ ~(pool /\ Fault = "handler" /\ serving /\ phase[1] = "dispatch")
           /\ UNCHANGED extra

RequestStop == /\ Stop /\ Fault \notin {"peer", "handler"}
               /\ during' = (posted /\ Len(signals) = 1)
               /\ Fault # "skip" \/ (during' /\ phase[1] = "pending")
               /\ UNCHANGED <<posted, serving, cancelled>>

\* The stop probe allows cancellation to finish before resuming the publisher.
CancelFirst == /\ during /\ Len(signals) = 1 /\ phase[1] = "pending"
               /\ phase' = [phase EXCEPT ![1] = "exit"] /\ cancelled' = TRUE
               /\ UNCHANGED <<registered, pool, signals, stopped, onStack, posted, during, serving>>

\* Keep socket and retry dispatch distinct when the first worker yields.
DeferWorker(i) == /\ Yield(i) /\ serving' = (phase[i] = "socket")
                  /\ UNCHANGED <<posted, during, cancelled>>
Run(i) == (Resume(i) \/ Dispatch(i)) /\ UNCHANGED extra
Advance == SignalFirst \/ Post \/ Publish \/ RequestStop \/ CancelFirst
           \/ (\E i \in Workers : DeferWorker(i) \/ Run(i))
Tick == Advance \/ (Done /\ UNCHANGED allVars)
Launch == Start /\ [][Tick]_allVars /\ WF_allVars(Advance)

Posting == (posted => pool) /\ (Len(signals) = 2 => posted = pool)
AfterStop == during => phase[2] \in {"waiting", "exit"}
NoPendingStop == ~(cancelled /\ Done)
FirstHasPriority == ~(pool /\ phase[1] = "waiting" /\ phase[2] = "dispatch")
========================================================================
