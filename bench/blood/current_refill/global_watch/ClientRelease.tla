--------------------------- MODULE ClientRelease ---------------------------
EXTENDS Naturals
CONSTANT Mode
VARIABLES ready, parent, copies, running, closed
vars == <<ready, parent, copies, running, closed>>
Kids == {1, 2}

\* Two forked incumbents. copies[k] lists the endpoints still held by
\* child k. The parent starts with both. No failures or reconnections.
Init == /\ ready = {} /\ parent = Kids
        /\ copies = [k \in Kids |-> Kids]
        /\ running = {} /\ closed = {}

Ready(k) == /\ k \notin ready
            /\ ready' = ready \cup {k}
            /\ copies' = [copies EXCEPT ![k] = IF Mode = "sibling" THEN Kids ELSE {k}]
            /\ UNCHANGED <<parent, running, closed>>

Drop == /\ ready = Kids /\ parent = Kids
        /\ parent' = IF Mode = "parent" THEN {1} ELSE {}
        /\ UNCHANGED <<ready, copies, running, closed>>

Go(k) == /\ k \in ready /\ k \notin running
         /\ (parent # Kids \/ Mode = "early")
         /\ running' = running \cup {k}
         /\ UNCHANGED <<ready, parent, copies, closed>>

Finish(k) == /\ k \in running /\ k \notin closed
             /\ closed' = closed \cup {k}
             /\ copies' = [copies EXCEPT ![k] = @ \ {k}]
             /\ UNCHANGED <<ready, parent, running>>

Next == Drop \/ (\E k \in Kids : Ready(k) \/ Go(k) \/ Finish(k))
        \/ (closed = Kids /\ UNCHANGED vars)

\* A peer whose owner finishes must not be kept open by anyone else.
Goal == \A k \in closed : k \notin parent /\ (\A j \in Kids : k \notin copies[j])
============================================================================
