--------------------------- MODULE WorkerProbe ---------------------------
EXTENDS Naturals
CONSTANT Mode
VARIABLES socket, owner, opened, checking, pending, unsafe
vars == <<socket, owner, opened, checking, pending, unsafe>>

\* Two workers each sample once. Owner 3 is the returning watch.
Init == /\ socket = TRUE /\ owner = 0 /\ opened = FALSE
        /\ checking = 0 /\ pending = {1,2,3} /\ unsafe = FALSE

Acquire(w) == /\ w \in pending /\ owner = 0
              /\ owner' = w /\ pending' = pending \ {w}
              /\ UNCHANGED <<socket, opened, checking, unsafe>>

Sample(w) == /\ w \in 1..2 /\ owner = w /\ checking = 0
             /\ (socket \/ Mode = "absent")
             /\ opened' = TRUE /\ checking' = w
             /\ owner' = IF Mode = "early" THEN 0 ELSE w
             /\ UNCHANGED <<socket, pending, unsafe>>

Finish(w) == /\ w \in 1..2 /\ owner = w
             /\ (checking = w \/ ~socket)
             /\ owner' = 0 /\ checking' = 0
             /\ UNCHANGED <<opened, socket, pending, unsafe>>

HandBack == /\ owner = 3 /\ owner' = 0 /\ socket' = FALSE
            /\ opened' = (Mode = "leak" /\ opened)
            /\ unsafe' = (checking # 0)
            /\ UNCHANGED <<checking, pending>>

Next == (\E w \in 1..3: Acquire(w) \/ Sample(w) \/ Finish(w))
        \/ HandBack \/ UNCHANGED vars
Goal == /\ ~unsafe /\ (~socket => ~opened)
        /\ (Mode = "witness" => socket \/ pending # {} \/ owner # 0)
============================================================================
