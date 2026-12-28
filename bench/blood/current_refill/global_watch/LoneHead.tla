----------------------------- MODULE LoneHead -----------------------------
EXTENDS Naturals
CONSTANT Mode
VARIABLES owner, busy, since, now, peer, free, offered, event
vars == <<owner, busy, since, now, peer, free, offered, event>>

\* Condition on the skipped branch: the slow owner just popped the
\* last due continuation. One other worker waits. One new readiness
\* event may race publication or later work. Clock ticks are ms.
Init == /\ owner = "publishing" /\ busy = TRUE /\ since = 0 /\ now = 1
        /\ peer = "waiting" /\ free = 1 /\ offered = 0 /\ event = "absent"
Skip ==
    /\ owner = "publishing" /\ owner' = "aside"
    /\ since' = IF Mode = "zero" THEN 0 ELSE now
    /\ free' = IF Mode = "debit" THEN free-1 ELSE free
    /\ UNCHANGED <<busy, now, peer, offered, event>>
Tick ==
    /\ owner # "publishing" /\ now < 4 /\ now' = now+1
    /\ UNCHANGED <<owner, busy, since, peer, free, offered, event>>
Arrive ==
    /\ event = "absent" /\ event' = "ready"
    /\ UNCHANGED <<owner, busy, since, now, peer, free, offered>>
OtherJob ==
    /\ owner # "publishing" /\ peer = "waiting"
    /\ peer' = "other" /\ free' = free-1
    /\ UNCHANGED <<owner, busy, since, now, offered, event>>

\* One successful watchdog offer (CAS plus send) when a worker is
\* free. Otherwise a qualifying watchdog may itself take the watch.
Guard ==
    LET send == free > 0
    IN /\ owner = "aside" /\ since # 0 /\ (now >= since+1 \/ Mode = "early")
       /\ Mode # "disable"
       /\ owner' = IF send THEN owner ELSE "guard"
       /\ peer' = IF send THEN "hint" ELSE peer
       /\ free' = IF send THEN free-1 ELSE free
       /\ since' = IF send THEN now ELSE 0
       /\ offered' = IF send THEN now ELSE offered
       /\ UNCHANGED <<busy, now, event>>
Finish ==
    /\ busy /\ owner # "publishing" /\ busy' = FALSE
    /\ UNCHANGED <<owner, since, now, peer, free, offered, event>>
Retake ==
    /\ owner = "aside" /\ (~busy \/ Mode = "abandon")
    /\ owner' = "local" /\ since' = 0
    /\ UNCHANGED <<busy, now, peer, free, offered, event>>
Receive ==
    /\ peer = "hint" /\ peer' = "awake"
    /\ owner' = IF owner = "aside" THEN "helper" ELSE owner
    /\ since' = 0
    /\ UNCHANGED <<busy, now, free, offered, event>>
Dispatch ==
    /\ event = "ready" /\ owner \in {"local","helper","guard"}
    /\ event' = "handled"
    /\ UNCHANGED <<owner, busy, since, now, peer, free, offered>>
Next == Skip \/ Tick \/ Arrive \/ OtherJob \/ Guard \/ Finish \/ Retake
        \/ Receive \/ Dispatch \/ UNCHANGED vars

Goal ==
    /\ (owner = "aside") = (since # 0)
    /\ free = (IF peer = "waiting" THEN 1 ELSE 0)
    /\ offered # 1 /\ (owner = "guard" => now >= 2)
    /\ (owner = "local" => ~busy)
    /\ (owner = "aside" /\ now >= since+1 => ENABLED Guard)
    \* Enabled does not imply scheduled. The continuation can stay
    \* busy and readiness unserved even after the first watchdog tick.
    /\ (Mode = "delayed" => ~(busy /\ event = "ready" /\ now = 4 /\ since = 1))
    /\ (Mode = "help" => ~(busy /\ event = "handled" /\ owner = "helper"))
    /\ (Mode = "alone" => ~(busy /\ event = "handled" /\ owner = "guard" /\ peer = "other"))
    /\ (Mode = "own" => ~(event = "handled" /\ owner = "local" /\ now = 1))
    /\ (Mode = "race" => ~(owner = "local" /\ peer = "awake"))
============================================================================
