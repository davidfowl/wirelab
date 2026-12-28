--------------------------- MODULE GuardRetry ---------------------------
EXTENDS Naturals
CONSTANT Mode
VARIABLES now, since, offered, owner, phase, sent, received, heldUntil
vars == <<now, since, offered, owner, phase, sent, received, heldUntil>>

\* One room, ticks of WATCH_NS (1 ms). A quick publication left the
\* handler busy. Two without_watch workers are already counted. No other
\* traffic, shutdown or channel failure. Explore only two due visits.
Init == /\ now = 1 /\ since = 1 /\ offered = 0 /\ owner = "aside"
        /\ phase = "visit" /\ sent = 0 /\ received = 0 /\ heldUntil = 0

Free == 2 - sent
Delay == IF Mode = "late" /\ since = offered THEN 500 ELSE 1
Due == since # 0 /\ now >= since + Delay

\* The first worker may receive on either side of the next guard tick.
\* By the checkpoint both available deliveries and the prompt worker's
\* take_up have run. This is a bounded schedule, not a fairness claim.
Tick == /\ phase = "visit" /\ ~Due /\ now < 4
        /\ (now = 3 => received = sent)
        /\ now' = now + 1
        /\ UNCHANGED <<since, offered, owner, phase, sent, received, heldUntil>>

\* offer_watch: uncontested CAS refreshes since, successful send_job
\* debits free. No one else can take the watch on the first delivery.
Offer == /\ phase = "visit" /\ Due /\ now < 4 /\ since # offered /\ Free > 0
         /\ since' = now /\ offered' = now /\ sent' = sent + 1
         /\ UNCHANGED <<now, owner, phase, received, heldUntil>>

\* Same offered stamp: guard_open takes rather than offering again.
Retry == /\ phase = "visit" /\ Due /\ now < 4 /\ since = offered
         /\ owner = "aside" /\ owner' = "guard" /\ since' = 0
         /\ phase' = "keep"
         /\ UNCHANGED <<now, offered, sent, received, heldUntil>>

\* keep_for_workers skips its busy loop and republishes before sending.
Keep == /\ phase = "keep" /\ Free > 0
        /\ owner' = "aside" /\ since' = now /\ phase' = "send"
        /\ UNCHANGED <<now, offered, sent, received, heldUntil>>

Send == /\ phase = "send" /\ offered' = now /\ phase' = "visit"
        /\ sent' = IF Mode = "omit" THEN sent ELSE sent + 1
        /\ UNCHANGED <<now, since, owner, received, heldUntil>>

Receive == /\ received < sent /\ received' = received + 1
           /\ heldUntil' = IF received = 0 THEN now + 200 ELSE heldUntil
           /\ phase' = IF received = 0 THEN phase ELSE "take"
           /\ UNCHANGED <<now, since, offered, owner, sent>>

Take == /\ phase = "take" /\ phase' = "visit"
        /\ owner' = IF owner = "aside" THEN "second" ELSE owner
        /\ since' = 0
        /\ UNCHANGED <<now, sent, received, heldUntil, offered>>

Next == Tick \/ Offer \/ Retry \/ Keep \/ Send \/ Receive \/ Take
        \/ (now = 4 /\ UNCHANGED vars)

Goal == /\ (owner = "aside") = (since # 0)
        /\ (now = 4 => (owner = "second" /\ offered = 3 /\ now < heldUntil))
        /\ ~(Mode = "witness" /\ now = 4 /\ heldUntil = 202)
=========================================================================
