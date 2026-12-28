----------------------------- MODULE ConfirmCost -----------------------------
EXTENDS Naturals
CONSTANT Mode
VARIABLES cost, pc, spent, before, written, observed, quick, sampled
vars == <<cost, pc, spent, before, written, observed, quick, sampled>>

\* confirm_cost.update changes note_cost in the disposable Blood room.
\* Each relaxed load and store is a separate atomic action on one word.
\* Loads see the latest store in this interleaving. A worker may pause
\* after its load, then overwrite a newer value. This is a subset of
\* relaxed executions, not a memory model or a scheduler guarantee.
\* Workers 1 and 2 race. Sample 3 runs after both and an observation.
\* with_watch reads the hint independently. No job or time bound follows.
\* Integer ns, finite samples, no overflow. See ConfirmCost.lean for the
\* arithmetic over arbitrary samples, independent of interleaving.

Average(b,s) == b - (b \div 8) + ((IF s < 400000 THEN s ELSE 400000) \div 8)
Publish(b,s) ==
    LET raw == Average(b,s)
        below == IF Mode = "inclusive" THEN b <= 50000 ELSE b < 50000
    IN IF Mode # "unclipped" /\ below /\ raw > 50000 THEN 50000 ELSE raw

Samples(i) ==
    CASE Mode = "safe" -> IF i = 3 THEN {49999,50007,50008,400000}
                                       ELSE {0,190000,190008,400000,400008}
      [] Mode = "cool" /\ i = 2 -> {0}
      [] Mode = "round" /\ i = 3 -> {50007}
      [] Mode = "confirm" /\ i = 3 -> {50008}
      [] OTHER -> {400000}

Init ==
    /\ cost \in (IF Mode = "safe" THEN {0,30000,49999,50000,50001,400007} ELSE {30000})
    /\ pc = <<0,0,0>> /\ spent = pc /\ before = pc /\ written = pc
    /\ sampled = 0 /\ observed = cost /\ quick = (cost <= 50000)

Load(i) ==
    /\ pc[i] = 0 /\ (i # 3 \/ sampled = 2)
    /\ pc' = [pc EXCEPT ![i] = 1]
    /\ before' = [before EXCEPT ![i] = cost]
    /\ \E s \in Samples(i) : spent' = [spent EXCEPT ![i] = s]
    /\ UNCHANGED <<cost, written, observed, quick, sampled>>

Store(i) ==
    /\ pc[i] = 1
    /\ pc' = [pc EXCEPT ![i] = 2]
    /\ cost' = Publish(before[i], spent[i])
    /\ written' = [written EXCEPT ![i] = cost']
    /\ UNCHANGED <<spent, before, observed, quick, sampled>>

Done(i) == IF pc[i] = 2 THEN 1 ELSE 0
Count == Done(1) + Done(2) + Done(3)
Observe ==
    /\ sampled < Count
    /\ sampled' = Count /\ observed' = cost
    /\ quick' = (IF Mode = "strict" THEN cost < 50000 ELSE cost <= 50000)
    /\ UNCHANGED <<cost, pc, spent, before, written>>

Next == (\E i \in 1..3 : Load(i) \/ Store(i)) \/ Observe \/ UNCHANGED vars

\* Check the value each worker actually published, even after overwrite.
Valid(i) ==
    LET b == before[i]
        s == spent[i]
        raw == Average(b,s)
        w == written[i]
    IN pc[i] = 2 =>
       /\ w <= 400007
       /\ (b < 50000 => w <= 50000)
       /\ (b = 50000 => ((w > 50000) = (s >= 50008)))
       /\ w = (IF b < 50000 /\ raw > 50000 THEN 50000 ELSE raw)

\* Negated reachability queries. In the lost case both updates read
\* 30000 and publish 50000. A new read at 50000 can still go slow.
Collision == before[1] = 30000 /\ before[2] = 30000
Goal ==
    /\ \A i \in 1..3 : Valid(i)
    /\ quick = (observed <= 50000)
    /\ (sampled = Count => observed = cost)
    /\ (Mode = "lost" => ~(sampled = 2 /\ Collision /\ quick))
    /\ (Mode = "fresh" => ~(sampled = 2 /\ before[2] = 50000 /\ ~quick))
    /\ (Mode = "cool" => ~(sampled = 2 /\ Collision /\ observed = 26250))
    /\ (Mode = "round" => ~(sampled = 3 /\ Collision /\ quick))
    /\ (Mode = "confirm" => ~(sampled = 3 /\ Collision /\ ~quick))
=============================================================================
