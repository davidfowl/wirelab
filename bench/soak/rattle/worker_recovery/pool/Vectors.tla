---------------------------- MODULE Vectors ----------------------------
EXTENDS Naturals, FiniteSets

CONSTANT Fault
VARIABLES phase, idle, free
vars == <<phase, idle, free>>
Callers == 1..3
In(p) == {i \in Callers : phase[i] = p}

\* All three full grants have already been issued. One grant per caller.
Init == /\ phase = [i \in Callers |-> "granted"]
        /\ idle = 0 /\ free = 0

Move(i, p) == phase' = [phase EXCEPT ![i] = p]

\* The first positive slice pops a cleared vector or allocates on a miss.
First(i) ==
    /\ phase[i] = "granted"
    /\ Move(i, "reading")
    /\ idle' = IF idle = 0 THEN 0 ELSE idle - 1
    /\ UNCHANGED free

\* A full callback can return storage before the response ends.
Return(i) ==
    /\ phase[i] = "reading"
    /\ Move(i, "output")
    /\ idle' = IF idle < 2 \/ Fault = "uncapped" THEN idle + 1 ELSE idle
    /\ free' = IF Fault = "early" THEN free + 1 ELSE free

\* No payload, short body or cancelled read. No vector enters the pool.
Discard(i) ==
    /\ phase[i] \in {"granted", "reading"}
    /\ Move(i, "output")
    /\ UNCHANGED <<idle, free>>

Finish(i) ==
    /\ phase[i] = "output"
    /\ Move(i, "done")
    /\ free' = free + 1
    /\ UNCHANGED idle

Advance(i) == First(i) \/ Return(i) \/ Discard(i) \/ Finish(i)
Done == In("done") = Callers
Next == (\E i \in Callers : Advance(i)) \/ (Done /\ UNCHANGED vars)
Base == Init /\ [][Next]_vars
Spec == Base /\ (\A i \in Callers : WF_vars(Advance(i)))

Cap == idle <= 2
Storage == idle + Cardinality(In("reading")) <= 3
Credit == free = Cardinality(In("done"))
Recovery == <>(Done /\ free = 3)
=======================================================================
