------------------------------ MODULE Overlap ------------------------------
EXTENDS Naturals, FiniteSets

CONSTANT Policy
Peers == {"answered", "silent"}
VARIABLES tick, chosen, retired, free, served
vars == <<tick, chosen, retired, free, served>>

\* Six active slots stay occupied. The two idle marks are unchanged until
\* retirement. At the first snapshot their ages are 150 and 125 ms.
\* Crossing the floor advances the clock but need not run either worker.
Init == /\ tick = 150 /\ chosen = {} /\ retired = {} /\ free = {}
        /\ served = FALSE
Age(i) == IF i = "answered" THEN tick ELSE tick - 25
Floor(i) == IF Policy = "stock" \/ i = "silent" THEN 100 ELSE 300
Ready(i) == Age(i) >= Floor(i)
Ahead(j,i) ==
    IF Policy = "due"
    THEN Floor(j) + Age(i) < Floor(i) + Age(j)
    ELSE Age(j) > Age(i) /\ (Policy # "ranked" \/ Ready(j))

\* Selection returns before the last receive. The selected worker has
\* not yet published a closing mark. The other can still run a scan.
Select(i) ==
    /\ ~served /\ retired = {} /\ i \notin chosen /\ Ready(i)
    /\ ~\E j \in Peers \ {i} : Ahead(j,i)
    /\ chosen' = chosen \cup {i}
    /\ UNCHANGED <<tick, retired, free, served>>
Advance ==
    /\ tick = 150 /\ tick' = 300
    /\ UNCHANGED <<chosen, retired, free, served>>
\* The receive returns WouldBlock. No new input on the two idle sockets.
Retire(i) ==
    /\ i \in chosen \ retired /\ retired' = retired \cup {i}
    /\ UNCHANGED <<tick, chosen, free, served>>
Release(i) ==
    /\ i \in retired \ free /\ free' = free \cup {i}
    /\ UNCHANGED <<tick, chosen, retired, served>>
Accept ==
    /\ ~served /\ free # {} /\ served' = TRUE
    /\ UNCHANGED <<tick, chosen, retired, free>>

Done == served /\ chosen = free
Work == ~Done /\ (Advance \/ Accept \/
        (\E i \in Peers : Select(i) \/ Retire(i) \/ Release(i)))
Next == Work \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)

Accounting == /\ free \subseteq retired /\ retired \subseteq chosen
              /\ chosen \subseteq Peers /\ (served => free # {})
OneRelease == Cardinality(free) <= 1
OneSelection == Cardinality(chosen) <= 1
Progress == <>Done
=============================================================================
