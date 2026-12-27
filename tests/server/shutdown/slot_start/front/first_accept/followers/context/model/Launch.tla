------------------------------ MODULE Launch ------------------------------
EXTENDS Naturals
CONSTANT Mode
VARIABLES slots, pending, ready, attempted, returned, atDrain
vars == <<slots, pending, ready, attempted, returned, atDrain>>
All == 0..(slots-1)
Followers == All \ {0}
LocalOwner == Mode \in {"captured","lost"}

\* All slots registered and Task.WhenAll owned. The stored launch task
\* posts all workers. In the split build the first slot may run inline.
Init == /\ slots \in 2..5
        /\ attempted \in IF Mode = "stored" THEN {{}} ELSE {{}, {0}}
        /\ pending = IF Mode = "stored" THEN {} ELSE Followers
        /\ ready = All \ (pending \cup attempted)
        /\ returned = FALSE /\ atDrain = {}

\* The captured owner's callback completes before Drain can look again.
Broadcast == /\ LocalOwner /\ pending # {}
             /\ ready' = ready \cup (IF Mode = "lost" THEN pending \ {1} ELSE pending)
             /\ pending' = {}
             /\ UNCHANGED <<slots, attempted, returned, atDrain>>

\* Outside the context the owner may post before or after an empty check,
\* or straddle it. Each follower awaits the stored task on this context.
PoolPost == /\ Mode = "detached"
            /\ \E i \in pending :
                 /\ pending' = pending \ {i} /\ ready' = ready \cup {i}
            /\ UNCHANGED <<slots, attempted, returned, atDrain>>

\* Drain chooses any queued continuation. After its first return, further
\* attempts require the host to pump the same context again.
Attempt == /\ \E i \in ready :
                /\ ready' = ready \ {i} /\ attempted' = attempted \cup {i}
           /\ UNCHANGED <<slots, pending, returned, atDrain>>

Empty == /\ ~returned /\ ready = {} /\ (~LocalOwner \/ pending = {})
         /\ returned' = TRUE /\ atDrain' = attempted
         /\ UNCHANGED <<slots, pending, ready, attempted>>

Done == returned /\ pending = {} /\ ready = {}
Step == Broadcast \/ PoolPost \/ Attempt \/ Empty
Next == Step \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Step)
Progress == <>(returned /\ attempted = All)
Disjoint == /\ pending \cap ready = {}
            /\ attempted \cap (ready \cup pending) = {}
            /\ atDrain \subseteq attempted
Capacity == returned => atDrain = All

\* Keep both outcomes of the same four-slot pool launch.
NoLate == ~(slots = 4 /\ Done /\ atDrain = {0} /\ attempted = All)
NoEarly == ~(slots = 4 /\ Done /\ atDrain = All)
===========================================================================
