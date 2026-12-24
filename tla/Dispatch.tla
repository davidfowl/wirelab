---------------------------- MODULE Dispatch ----------------------------
EXTENDS Naturals
CONSTANT Fault
VARIABLES free, phase, far, released, outcome
vars == <<free, phase, far, released, outcome>>

\* A has accepted three bytes and written the first response byte. One
\* independent request can use another socket loop. B, C and the release
\* request share A's loop. Each has a free connection slot.
Init == /\ free = (IF Fault = "early" THEN 4 ELSE 1)
        /\ phase = "probe" /\ far = FALSE /\ released = FALSE
        /\ outcome = "pending"
Other == /\ ~far /\ far' = TRUE
         /\ UNCHANGED <<free,phase,released,outcome>>

\* A synchronous inline wait stops delivery of all completions on this loop.
Probe == /\ phase = "probe" /\ Fault # "inline"
         /\ phase' = IF free >= 2 THEN "badGrant" ELSE "fit"
         /\ UNCHANGED <<free,far,released,outcome>>
Fit == /\ phase = "fit" /\ free >= 1
       /\ phase' = "waiting" /\ free' = free - 1
       /\ UNCHANGED <<far,released,outcome>>
\* The release request has no content. Refusing it when free = 0 would
\* make the suspended writer wait for its own completion.
Signal == /\ phase = "waiting" /\ (free > 0 \/ Fault # "zero")
          /\ released' = TRUE /\ phase' = "running"
          /\ UNCHANGED <<free,far,outcome>>
Finish == /\ phase = "running" /\ released
          /\ outcome' \in {"complete", "aborted"}
          /\ free' = CASE Fault = "leak" /\ outcome' = "aborted" -> free
                          [] Fault = "double" -> free + 6
                          [] OTHER -> free + 3
          /\ phase' = "reuse"
          /\ UNCHANGED <<far,released>>
Reuse == /\ phase = "reuse"
         /\ phase' = IF free >= 3 THEN "last" ELSE "badRefusal"
         /\ free' = free - 3
         /\ UNCHANGED <<far,released,outcome>>
Last == /\ phase = "last"
        /\ phase' = IF free = 0 THEN "done" ELSE "badGrant"
        /\ UNCHANGED <<free,far,released,outcome>>

Done == far /\ phase \in {"done", "badRefusal", "badGrant"}
Work == ~Done /\ (Other \/ Probe \/ Fit \/ Signal \/ Finish \/ Reuse \/ Last)
Next == Work \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)
NoExtraGrant == phase # "badGrant"
Returned == phase # "badRefusal"
Progress == <>Done
==========================================================================
