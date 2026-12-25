----------------------------- MODULE Outcome -----------------------------
EXTENDS Naturals
CONSTANT Fault
VARIABLES phase, cause, leased, pending, first, count, outcome
vars == <<phase, cause, leased, pending, first, count, outcome>>

\* One committed response and one outstanding write. At most one external
\* failure. Cancellation is observed before transport cleanup can finish.
Init == /\ phase = "producing" /\ cause = "none" /\ leased = TRUE
        /\ pending = FALSE /\ first = "none" /\ count = 0 /\ outcome = "none"

\* Independent event oracle. A producer returning normally before any
\* failure abandons the still live operation. Earlier failures keep priority.
Record(kind) == first' = IF first = "none" THEN kind ELSE first

Fail(kind) ==
    /\ cause = "none" /\ cause' = kind /\ Record(kind)
    /\ leased' = (kind # "transport")
    /\ UNCHANGED <<phase, pending, count, outcome>>

\* A cancelled I/O may still retain the buffer. A transport error is
\* observed at completion. Do not collapse cancellation into completion.
FinishIO ==
    /\ leased /\ cause # "none" /\ leased' = FALSE
    /\ UNCHANGED <<phase, cause, pending, first, count, outcome>>

ExitProducer ==
    /\ phase = "producing" /\ Record("application")
    /\ phase' = IF cause \in {"abort", "timeout"} THEN "exception" ELSE "normal"
    /\ pending' = leased
    /\ UNCHANGED <<cause, leased, count, outcome>>

\* A non-duplex producer throws its own cancellation with the server
\* token still live. Its exception resumes only after releasing the lease.
CancelSelf ==
    /\ phase = "producing" /\ cause = "none" /\ Record("application")
    /\ phase' = "self" /\ pending' = TRUE
    /\ count' = IF Fault = "early" THEN 1 ELSE count
    /\ outcome' = IF Fault = "early" THEN "application" ELSE outcome
    /\ UNCHANGED <<cause, leased>>

\* Remember whether an earlier cancellation was unwinding the producer.
Join ==
    /\ phase \in {"normal", "exception", "self"} /\ ~leased
    /\ phase' = IF phase = "normal" THEN "joined" ELSE
                IF phase = "self" THEN "cancelled" ELSE "unwinding"
    /\ UNCHANGED <<cause, leased, pending, first, count, outcome>>

Decision ==
    IF phase = "cancelled" THEN
        IF Fault = "late" /\ cause \in {"abort", "timeout"} THEN cause ELSE "application"
    ELSE IF phase = "unwinding" /\ Fault # "reverse" THEN cause
    ELSE IF (pending /\ Fault # "previous") \/ Fault = "all" THEN "application"
    ELSE cause

Dispose ==
    /\ phase \in {"joined", "unwinding", "cancelled"} \/ (Fault = "skipJoin" /\ phase = "normal")
    /\ phase' = "done" /\ count' = count + 1 /\ outcome' = Decision
    /\ UNCHANGED <<cause, leased, pending, first>>

Worker == CancelSelf \/ ExitProducer \/ Join \/ Dispose
Transport == (\E k \in {"transport", "abort", "timeout"} : Fail(k)) \/ FinishIO
Next == Worker \/ Transport \/ (phase = "done" /\ UNCHANGED vars)
\* Assume a failure eventually occurs and cleanup eventually completes.
Spec == Init /\ [][Next]_vars /\ WF_vars(Worker) /\ WF_vars(Transport)
Once == count = (IF phase = "done" THEN 1 ELSE 0)
SafeLease == phase = "done" => ~leased
FirstCause == phase = "done" => outcome = first
Progress == <>(phase = "done" /\ ~leased)
=========================================================================
