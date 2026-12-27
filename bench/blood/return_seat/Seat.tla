------------------------------- MODULE Seat -------------------------------
EXTENDS Naturals
CONSTANT Fault
VARIABLES worker, watch, seen, observed, prior, moved, departures, accepted
vars == <<worker,watch,seen,observed,prior,moved,departures,accepted>>
\* One waiter. Start saturated. The worker passed its first full check.
\* moved abstracts distinct stamps: initial, committed, then released.
Init == /\ worker = "sample" /\ watch = "clock"
        /\ seen = 0 /\ observed = 0 /\ prior = 0 /\ moved = 0
        /\ departures = 0 /\ accepted = FALSE

Full == departures = (IF accepted THEN 1 ELSE 0)
Pending == moved = 1
Live == Pending /\ worker # "expired"
Announced == moved # 0
Retired == watch = "retired"

\* Snapshot before testing the queue. Checking full only BEFORE this
\* snapshot can pair the new generation with an older occupancy check.
Sample ==
    /\ worker = "sample" /\ seen' = departures /\ worker' = "full"
    /\ UNCHANGED <<watch,observed,prior,moved,departures,accepted>>
FullCheck ==
    /\ worker = "full" /\ seen' = seen
    /\ worker' = IF Full \/ Fault \in {"old","early"} THEN "queue" ELSE "keep"
    /\ UNCHANGED <<watch,observed,prior,moved,departures,accepted>>
Probe ==
    /\ worker = "queue"
    /\ worker' = IF accepted THEN "keep" ELSE "commit"
    /\ UNCHANGED <<watch,seen,observed,prior,moved,departures,accepted>>
Claim ==
    /\ worker = "commit"
    /\ LET ok == Fault = "old" \/ (Full /\ (seen = departures \/ Fault = "generation"))
       IN /\ moved' = IF ok THEN 1 ELSE moved
          /\ worker' = IF ok THEN "close" ELSE IF accepted THEN "late" ELSE "keep"
    /\ UNCHANGED <<watch,seen,observed,prior,departures,accepted>>

\* Confirmation after the earlier positive scan. Snapshot with longest.
Clock ==
    /\ watch = "clock" /\ prior' = moved /\ watch' = "sample"
    /\ UNCHANGED <<worker,seen,observed,moved,departures,accepted>>
Longest ==
    /\ watch = "sample" /\ observed' = departures /\ watch' = "queue"
    /\ UNCHANGED <<worker,seen,prior,moved,departures,accepted>>
Confirm ==
    /\ watch = "queue"
    /\ watch' = IF (Full \/ Fault = "old") /\ ~Live /\ ~accepted THEN "commit" ELSE "wait"
    /\ UNCHANGED <<worker,seen,observed,prior,moved,departures,accepted>>
\* Nine seats: a claim published after confirmation can cross its
\* millisecond expiry boundary while the owner still holds the seat.
Expire ==
    /\ watch = "commit" /\ worker = "close" /\ Live
    /\ worker' = "expired"
    /\ UNCHANGED <<watch,seen,observed,prior,moved,departures,accepted>>
Retire ==
    /\ watch = "commit"
    /\ LET ok == Fault \in {"old","guard"} \/
                    (Full /\ departures = observed /\ ~Live
                     /\ (moved = prior \/ Fault = "stamp"))
       IN /\ departures' = IF ok THEN departures+1 ELSE departures
          /\ watch' = IF ok THEN "retired" ELSE "veto"
    /\ UNCHANGED <<worker,seen,observed,prior,moved,accepted>>

\* The announced response eventually may release its own seat. Only
\* the watcher can then accept. Refill does not undo a departure.
Release ==
    /\ Pending /\ moved' = 2 /\ departures' = departures + 1
    /\ UNCHANGED <<worker,watch,seen,observed,prior,accepted>>
Refill ==
    /\ watch \in {"retired","wait","veto"} /\ ~Full /\ ~accepted
    /\ accepted' = TRUE
    /\ UNCHANGED <<worker,watch,seen,observed,prior,moved,departures>>
Step == Sample \/ FullCheck \/ Probe \/ Claim \/ Clock \/ Longest \/ Confirm \/ Expire \/ Retire \/ Release \/ Refill
Spec == Init /\ [][Step \/ (UNCHANGED vars)]_vars

One == ~(Announced /\ Retired)
NoExpiredVeto == ~(worker = "expired" /\ watch = "veto" /\ Full /\ Pending
                    /\ observed = departures /\ prior = 0)
NoWorkerWin == ~(accepted /\ Announced /\ watch = "veto")
NoWatchWin == ~(accepted /\ Retired /\ worker = "late")
=============================================================================
