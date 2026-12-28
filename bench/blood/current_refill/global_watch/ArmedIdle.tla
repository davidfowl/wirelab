--------------------------- MODULE ArmedIdle ---------------------------
EXTENDS Naturals, FiniteSets
CONSTANT Mode
VARIABLES grouped, seats, phase, waiting, timer, awaiting, issued, workers, bell
vars == <<grouped, seats, phase, waiting, timer, awaiting, issued, workers, bell>>

\* As in QuietTable, one watch, two slots, two returning workers.
\* Partial stands for every parked NEVER stamp, including a prefix.
\* Table actions are serialized. The waiting flag and waker are separate.
Ids == 1..2
Full == "vacant" \notin {seats[1], seats[2]}
Idle == {i \in Ids: seats[i] = "idle"}
Polling == phase \in {"armed", "poll"}
Pending == \E w \in Ids: workers[w] # "free"
Init == /\ grouped \in BOOLEAN /\ seats = <<"busy", "busy">>
        /\ phase = "run" /\ waiting = FALSE /\ timer = FALSE
        /\ awaiting = FALSE /\ issued = 0
        /\ workers = <<"free", "free">> /\ bell = FALSE

\* The running watch dispatches or refills. Allow a full watch planning
\* a pressure timer to dispatch the sole candidate before the poll too.
\* Delayed notifications from earlier returns can survive these changes.
Dispatch(i) ==
    /\ phase = "run" \/ (phase = "armed" /\ timer /\ i \in Idle)
    /\ seats[i] # "busy"
    /\ seats' = [seats EXCEPT ![i] = IF @ = "vacant" THEN "idle" ELSE "busy"]
    /\ UNCHANGED <<grouped, phase, waiting, timer, awaiting, issued, workers, bell>>

Announce == /\ phase = "run" /\ phase' = "inspect" /\ waiting' = (Mode # "late")
            /\ UNCHANGED <<grouped, seats, timer, awaiting, issued, workers, bell>>
Snapshot ==
    LET quiet == grouped /\ Full /\ Idle = {}
    IN /\ phase = "inspect" /\ phase' = "armed"
       /\ timer' = (Full /\ ~quiet)
       /\ awaiting' = IF Mode = "redundant" THEN grouped /\ Full ELSE quiet /\ Mode # "omit"
       /\ issued' = 0
       /\ UNCHANGED <<grouped, seats, waiting, workers, bell>>

\* Under the same lock as Snapshot, one worker consumes the request.
\* issued counts new idle obligations for this snapshot only, never
\* unrelated early-deadline, departure or stop wakes, or older debts.
Put(w,i,s) ==
    LET before == Cardinality(Idle)
        after == IF s = "idle" THEN before + 1 ELSE before
        \* Also isolate the prefix case without a simultaneous vacancy wake.
        owe == IF Mode = "stale" \/ (Mode = "stalePrefix" /\ s = "partial")
               THEN awaiting /\ after > 0
               ELSE IF Mode = "old" THEN grouped /\ Full /\ before = 0 /\ after > 0
               ELSE awaiting /\ after > before
        clear == (owe /\ Mode # "twice") \/ (s = "partial" /\ Mode = "prefix")
        witness == Mode = "refill" /\ awaiting /\ before > 0 /\ s = "partial"
    IN /\ workers[w] = "free" /\ seats[i] = "busy"
       /\ seats' = [seats EXCEPT ![i] = s]
       /\ awaiting' = (awaiting /\ ~clear)
       \* A stale request may survive a poll return and an idle refill.
       \* Mark an invalid obligation even if a later flag check drops it.
       /\ workers' = [workers EXCEPT ![w] =
             IF witness THEN "preserved" ELSE IF ~owe THEN "free"
             ELSE IF s = "idle" THEN "check" ELSE "spurious"]
       /\ issued' = IF Polling /\ owe THEN issued + 1 ELSE issued
       /\ UNCHANGED <<grouped, phase, waiting, timer, bell>>

Check(w) == /\ workers[w] = "check"
            /\ workers' = [workers EXCEPT ![w] = IF waiting /\ Mode # "drop" THEN "ring" ELSE "free"]
            /\ UNCHANGED <<grouped, seats, phase, waiting, timer, awaiting, issued, bell>>
Ring(w) == /\ workers[w] = "ring"
           /\ workers' = [workers EXCEPT ![w] = "free"]
           /\ bell' = (bell \/ Mode # "pulse" \/ phase = "poll")
           /\ UNCHANGED <<grouped, seats, phase, waiting, timer, awaiting, issued>>

Sleep == /\ phase = "armed" /\ phase' = "poll" /\ waiting' = TRUE
         /\ UNCHANGED <<grouped, seats, timer, awaiting, issued, workers, bell>>
\* The current poll may also return for other events. Never rely on
\* those events to cover a missing idle wake. Neither a time bound nor
\* eventual scheduling follows from the presence of a pending worker.
Return == /\ phase = "poll" /\ phase' = "run" /\ waiting' = FALSE
          /\ timer' = FALSE /\ bell' = FALSE
          /\ UNCHANGED <<grouped, seats, awaiting, issued, workers>>
Next == Announce \/ Snapshot \/ Sleep \/ Return
        \/ (\E i \in Ids: Dispatch(i) \/ Check(i) \/ Ring(i))
        \/ (\E w,i \in Ids, s \in {"partial", "idle", "vacant"}: Put(w,i,s))
        \/ UNCHANGED vars

NeedsWake == phase = "poll" /\ Full /\ Idle # {} /\ ~timer
Goal ==
    /\ (NeedsWake => bell \/ Pending)
    /\ issued <= 1 /\ (timer => issued = 0)
    /\ (\A w \in Ids: workers[w] # "spurious")
    \* A prefix return after a refill must leave the old request intact.
    /\ (Mode = "refill" => (\A w \in Ids: workers[w] # "preserved"))
    \* Reach a prefix alongside the one eligible return, and two
    \* eligible returns covered by just one pre-poll wake.
    /\ (Mode = "kept" => ~(NeedsWake /\ seats = <<"partial", "idle">> /\ issued = 1 /\ bell))
    /\ (Mode = "both" => ~(phase = "armed" /\ Idle = Ids /\ issued = 1 /\ bell /\ ~Pending))
    \* Old and new obligations can coexist after a dispatch. An old
    \* checked wake alone can also coexist with a new pressure timer.
    /\ (Mode = "rearm" => ~(NeedsWake /\ Cardinality(Idle) = 1 /\ issued = 1
                            /\ workers = <<"ring", "check">>))
    /\ (Mode = "timer" => ~(phase = "poll" /\ timer /\ Idle = Ids /\ issued = 0
                            /\ workers = <<"ring", "free">>))
============================================================================
