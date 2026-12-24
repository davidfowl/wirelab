-------------------------- MODULE Pressure --------------------------
EXTENDS Naturals
CONSTANTS Fault, Size, Window
VARIABLES sent, taken, fast, slow, marker, free, fresh
vars == <<sent, taken, fast, slow, marker, free, fresh>>

\* Two slots. A's first byte has arrived. Its reader now waits for B's
\* first response. Size counts remaining data units before the successor.
Init == /\ sent = 0 /\ taken = 0 /\ fast = 0 /\ slow = "paused"
        /\ marker = FALSE /\ free = FALSE /\ fresh = FALSE
Send == /\ slow \in {"paused","reading"} /\ ~marker
        /\ sent < Size /\ sent - taken < Window
        /\ sent' = sent + 1
        /\ UNCHANGED <<taken,fast,slow,marker,free,fresh>>
Probe == /\ fast < 2 /\ (Fault # "serial" \/ sent = Size)
         /\ fast' = fast + 1
         /\ UNCHANGED <<sent,taken,slow,marker,free,fresh>>
Choose == /\ fast = 2 /\ slow = "paused"
          /\ slow' \in {"reading","aborted"}
          /\ UNCHANGED <<sent,taken,fast,marker,free,fresh>>
Take == /\ slow = "reading" /\ taken < sent
        /\ taken' = taken + 1
        /\ UNCHANGED <<sent,fast,slow,marker,free,fresh>>
\* The successor may be queued before its predecessor is read, but only
\* after the last byte of that predecessor was submitted in order.
Mark == /\ slow \in {"paused","reading"} /\ ~marker
        /\ (sent = Size \/ Fault = "short") /\ sent - taken < Window
        /\ marker' = TRUE
        /\ UNCHANGED <<sent,taken,fast,slow,free,fresh>>
Finish == /\ slow = "reading" /\ marker /\ taken = Size
          /\ slow' = "complete"
          /\ UNCHANGED <<sent,taken,fast,marker,free,fresh>>
Release == /\ ~free /\ (slow = "complete" \/ (slow = "aborted" /\ Fault # "leak"))
           /\ free' = TRUE
           /\ UNCHANGED <<sent,taken,fast,slow,marker,fresh>>
\* B remains live. A third request can only use A's old slot.
Recover == /\ fast = 2 /\ ~fresh /\ (free \/ Fault = "overbook")
           /\ fresh' = TRUE
           /\ UNCHANGED <<sent,taken,fast,slow,marker,free>>
Reuse == /\ fast = 2 /\ fresh /\ fast' = 3
         /\ UNCHANGED <<sent,taken,slow,marker,free,fresh>>

Done == fast = 3
Work == ~Done /\ (Send \/ Probe \/ Choose \/ Take \/ Mark \/ Finish \/ Release \/ Recover \/ Reuse)
Next == Work \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)
Bounds == taken <= sent /\ sent <= Size /\ sent - taken <= Window
Ordered == marker => sent = Size
Capacity == fresh => free
Progress == <>Done
=====================================================================
