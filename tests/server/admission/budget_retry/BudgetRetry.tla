---------------------------- MODULE BudgetRetry ----------------------------
EXTENDS Naturals
CONSTANT Capacity, Fault
VARIABLES free, phase, sample, losses, short
vars == <<free, phase, sample, losses, short>>

\* Two one-shot callers, named by the number of bytes each needs.
\* Atomic reads, compare-exchange and returns share one total order.
Callers == {2, 3}
Init == /\ free = Capacity
        /\ phase = [i \in Callers |-> "new"]
        /\ sample = [i \in Callers |-> 0]
        /\ losses = [i \in Callers |-> 0]
        /\ short = [i \in Callers |-> FALSE]

\* Reconstruct room from ownership alone, independently of free and sample.
Held(i) == IF phase[i] = "held" THEN i ELSE 0
Used == Held(2) + Held(3)
Observe(i) ==
    /\ sample' = [sample EXCEPT ![i] = free]
    /\ short' = [short EXCEPT ![i] = (Used + i > Capacity)]
    /\ UNCHANGED free

Load(i) ==
    /\ phase[i] = "new"
    /\ phase' = [phase EXCEPT ![i] = "trying"]
    /\ Observe(i) /\ UNCHANGED losses

\* The last observation may justify refusal even if the other caller
\* returns its bytes between that observation and the function returning.
Refuse(i) ==
    /\ phase[i] = "trying" /\ sample[i] < i
    /\ phase' = [phase EXCEPT ![i] = "refused"]
    /\ UNCHANGED <<free, sample, losses, short>>

Debit(i) ==
    /\ phase[i] = "trying" /\ sample[i] >= i
    /\ free = sample[i] \/ Fault = "stale"
    /\ free' = sample[i] - i
    /\ phase' = [phase EXCEPT ![i] = "held"]
    /\ UNCHANGED <<sample, losses, short>>

Lose(i) ==
    /\ phase[i] = "trying" /\ sample[i] >= i /\ free # sample[i]
    /\ Fault # "stale"
    /\ Observe(i)
    /\ losses' = [losses EXCEPT ![i] = @ + 1]
    /\ phase' = [phase EXCEPT ![i] = IF Fault = "stop" THEN "refused" ELSE "trying"]

Release(i) ==
    /\ phase[i] = "held"
    /\ free' = free + i
    /\ phase' = [phase EXCEPT ![i] = "returned"]
    /\ UNCHANGED <<sample, losses, short>>

Step(i) == Load(i) \/ Refuse(i) \/ Debit(i) \/ Lose(i) \/ Release(i)
Done == \A i \in Callers : phase[i] \in {"refused", "returned"}
Next == Step(3) \/ Step(2) \/ (Done /\ UNCHANGED vars)
\* Each continuously enabled caller eventually steps, including returning
\* its sole reservation. No cancellation, time bound or stream of newcomers.
Spec == Init /\ [][Next]_vars /\ (\A i \in Callers : WF_vars(Step(i)))

Accounting == free + Used = Capacity /\ Used <= Capacity
Justified == \A i \in Callers : phase[i] = "refused" => short[i]
RetryBound == \A i \in Callers : losses[i] <= 2
Progress == <>(Done /\ free = Capacity)
\* Deliberately too strong: both a debit and a release can invalidate a CAS.
OneLoss == losses[2] <= 1
=============================================================================
