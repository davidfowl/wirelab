------------------------------ MODULE Replies ------------------------------
EXTENDS Naturals, FiniteSets
CONSTANT Fault
\* Distinct deadlines ordered by arrival, four positive charges within
\* the limit individually. A new charge can force several evictions.
Cost == <<1, 1, 4, 3>>
Limit == 6
Peers == 1..4
VARIABLES offered, parked, held, killed, sent, nextReply, bad
vars == <<offered, parked, held, killed, sent, nextReply, bad>>

Init == /\ offered = 0 /\ parked = {} /\ held = 0 /\ killed = {}
        /\ sent = {} /\ nextReply = {} /\ bad = FALSE

\* One admission at a time. While above the limit, shedding owns the
\* turn. A writable peer may resume between turns, returning its charge.
Offer == /\ held <= Limit /\ offered < 4
         /\ offered' = offered + 1
         /\ parked' = parked \cup {offered'}
         /\ held' = held + Cost[offered']
         /\ UNCHANGED <<killed, sent, nextReply, bad>>

Shed(i) == /\ held > Limit /\ i \in parked
           /\ i < offered
           /\ IF Fault = "newest" THEN \A j \in parked : j < offered => i >= j
                                  ELSE \A j \in parked : i <= j
           /\ bad' = (bad \/ (\E j \in parked : j < i))
           /\ parked' = parked \ {i}
           /\ killed' = killed \cup {i}
           /\ held' = held - Cost[i]
           /\ UNCHANGED <<offered, sent, nextReply>>

Resume(i) == /\ held <= Limit /\ i \in parked
             /\ parked' = parked \ {i}
             /\ sent' = sent \cup {i}
             /\ held' = IF Fault = "leak" THEN held ELSE held - Cost[i]
             /\ UNCHANGED <<offered, killed, nextReply, bad>>

Follow(i) == /\ i \in ((IF Fault = "early" THEN 1..offered ELSE sent) \ nextReply)
             /\ nextReply' = nextReply \cup {i}
             /\ UNCHANGED <<offered, parked, held, killed, sent, bad>>

Done == offered = 4 /\ parked = {} /\ nextReply = sent
Step == Offer \/ (\E i \in Peers : Shed(i) \/ Resume(i) \/ Follow(i))
Next == Step \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Step)
Charge(i) == IF i \in parked THEN Cost[i] ELSE 0
Accounting == held = Charge(1) + Charge(2) + Charge(3) + Charge(4)
Order == nextReply \subseteq sent /\ (killed \intersect sent = {})
Oldest == ~bad
Partition == /\ parked \cup killed \cup sent = 1..offered
             /\ parked \intersect (killed \cup sent) = {}
Progress == <>Done
=============================================================================
