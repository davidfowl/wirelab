---------------------------- MODULE Credits ----------------------------
EXTENDS Naturals, FiniteSets
CONSTANT QueueOnly
VARIABLES phase, free, started
vars == <<phase, free, started>>
Jobs == 1..3
Limit == 2
Count(states) == Cardinality({j \in Jobs : phase[j] \in states})
Move(j, state) == phase' = [phase EXCEPT ![j] = state]

Init == /\ phase = [j \in Jobs |-> "new"]
        /\ free = Limit /\ started = 0

Reserve(j) ==
    /\ phase[j] = "new"
    /\ Move(j, IF free > 0 THEN "reserved" ELSE "refused")
    /\ free' = IF free > 0 THEN free - 1 ELSE free
    /\ UNCHANGED started

\* Startup is serialized. Failure can leave a successfully started prefix.
Target == IF QueueOnly THEN Count({"queued"}) + 1 ELSE Limit - free
Cover(j) ==
    /\ phase[j] = "reserved"
    /\ \/ /\ Move(j, "covered") /\ UNCHANGED free
          /\ started' = IF started < Target THEN Target ELSE started
       \/ /\ started < Target /\ started' \in started..(Target - 1)
          /\ Move(j, "failed") /\ free' = free + 1

Publish(j) == /\ phase[j] = "covered" /\ Move(j, "queued")
              /\ UNCHANGED <<free, started>>
Run(j) == /\ phase[j] = "queued" /\ Count({"running"}) < started
          /\ Move(j, "running") /\ UNCHANGED <<free, started>>
Finish(j) == /\ phase[j] = "running" /\ Move(j, "done")
             /\ free' = free + 1 /\ UNCHANGED started

Step == \E j \in Jobs : Reserve(j) \/ Cover(j) \/ Publish(j) \/ Run(j) \/ Finish(j)
Settled == \A j \in Jobs : phase[j] \in {"refused", "failed", "done"}
Next == Step \/ (Settled /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Step)

Capacity == /\ free \in 0..Limit /\ started \in 0..Limit
            /\ free + Count({"reserved", "covered", "queued", "running"}) = Limit
Coverage == Count({"queued", "running"}) <= started
Progress == <>(Settled /\ free = Limit)
=========================================================================
