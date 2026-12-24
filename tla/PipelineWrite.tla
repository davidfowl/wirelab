-------------------------- MODULE PipelineWrite --------------------------
EXTENDS Naturals
CONSTANT Fault
VARIABLES accepted, processed, phase, cancelled, failed, flushed
vars == <<accepted,processed,phase,cancelled,failed,flushed>>
Init == /\ accepted = 0 /\ processed = 0 /\ phase = "write"
        /\ cancelled = FALSE /\ failed = FALSE /\ flushed = FALSE

\* One unit is one complete request head. A pending operation can
\* succeed even when cancellation has already been requested.
Write == /\ phase = "write" /\ accepted < 2
         /\ accepted' = accepted + 1
         /\ phase' = IF cancelled /\ Fault # "lateWrite" THEN "closed"
                     ELSE IF accepted' = 2 THEN "flush" ELSE "write"
         /\ UNCHANGED <<processed,cancelled,failed,flushed>>
Flush == /\ phase = "flush" /\ flushed' = TRUE
         /\ phase' = IF cancelled /\ Fault # "lateFlush" THEN "closed" ELSE "read"
         /\ UNCHANGED <<accepted,processed,cancelled,failed>>
Cancel == /\ phase \in {"write","flush"} /\ ~cancelled /\ cancelled' = TRUE
          /\ UNCHANGED <<accepted,processed,phase,failed,flushed>>
Fail == /\ phase \in {"write","flush"} /\ failed' = TRUE
        /\ phase' = IF Fault = "reuse" /\ accepted = 1 THEN "ready" ELSE "closed"
        /\ UNCHANGED <<accepted,processed,cancelled,flushed>>
\* Origin can process a complete head before the next local write fails.
Process == /\ processed < accepted /\ processed' = processed + 1
           /\ UNCHANGED <<accepted,phase,cancelled,failed,flushed>>
Done == phase \in {"closed","read","ready"}
Work == Write \/ Flush \/ Fail \/ Cancel \/ Process
Next == Work \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)
Retire == failed => phase = "closed"
Receive == phase = "read" => (accepted = 2 /\ flushed /\ ~cancelled /\ ~failed)
\* Once cancelled, completion of a pending write must not start a flush.
NoFlush == [][(phase = "write" /\ cancelled) => phase' # "flush"]_vars
Progress == <>Done
========================================================================
