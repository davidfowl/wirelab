---------------------------- MODULE LocalPop ----------------------------
EXTENDS Naturals, FiniteSets
CONSTANT Mode
VARIABLES jobs, quick, offers, initial, owner, since, left, held, done,
          waiting, mutex, fast, observed, missed, inside
vars == <<jobs, quick, offers, initial, owner, since, left, held, done,
          waiting, mutex, fast, observed, missed, inside>>

\* One local turn (1), one helper attempt (2), one watchdog (3).
\* Job IDs are stack positions. A whole-watch transfer moves the
\* remaining stack with it. Neither fallback nor guard polls again.
Actors == 1..2
Init == /\ jobs \in 0..2 /\ quick \in BOOLEAN /\ offers \in 0..1
        /\ initial \in 0..1 /\ owner = "aside" /\ since = initial
        /\ left = jobs /\ held = <<0, 0>> /\ done = {}
        /\ waiting = Actors /\ mutex = 0 /\ fast = FALSE
        /\ observed = 0 /\ missed = FALSE /\ inside = FALSE

Eligible == quick /\ offers = 0 /\ left > 0
Pop == (quick \/ Mode = "slow") /\ (offers = 0 \/ Mode = "pending")
       /\ left > 0 /\ Mode # "fallback"

\* The slot can be temporarily empty inside the critical section.
\* In the split mutant the worker unlocks with the watch still private.
Local ==
    LET present == owner = "aside"
        take == present /\ Pop
    IN /\ mutex = 0 /\ 1 \in waiting
       /\ mutex' = 1 /\ waiting' = waiting \ {1}
       /\ fast' = take
       /\ owner' = IF ~present THEN owner ELSE IF ~take THEN "local"
                   ELSE IF Mode = "split" THEN "gap" ELSE "aside"
       /\ since' = IF ~present \/ ~take \/ Mode = "split" THEN 0
                   ELSE IF Mode = "stale" THEN since ELSE 2
       /\ held' = IF take /\ Mode # "lose" THEN [held EXCEPT ![1] = left] ELSE held
       /\ left' = IF take /\ Mode # "copy" THEN left - 1 ELSE left
       /\ UNCHANGED <<jobs, quick, offers, initial, done, observed, missed, inside>>

Restore ==
    /\ owner = "gap" /\ mutex = 0 /\ owner' = "aside" /\ since' = 2
    /\ UNCHANGED <<jobs, quick, offers, initial, left, held, done,
                   waiting, mutex, fast, observed, missed, inside>>

Help ==
    LET take == owner = "aside" /\ left > 0
    IN /\ mutex = 0 /\ 2 \in waiting
       /\ mutex' = 2 /\ waiting' = waiting \ {2}
       /\ missed' = (owner = "gap" /\ left > 0)
       /\ held' = IF take THEN [held EXCEPT ![2] = left] ELSE held
       /\ left' = IF take THEN left - 1 ELSE left
       /\ UNCHANGED <<jobs, quick, offers, initial, owner, since, done,
                      fast, observed, inside>>

\* guard_open can observe a nonzero expired stamp and later call
\* take_up without rechecking it. Select that branch, not offer_watch.
\* The observation can race the mutex. The transfer itself cannot.
Observe ==
    /\ observed = 0 /\ since # 0 /\ observed' = since
    /\ UNCHANGED <<jobs, quick, offers, initial, owner, since, left,
                   held, done, waiting, mutex, fast, missed, inside>>

Guard ==
    /\ observed # 0 /\ mutex = 0 /\ owner = "aside"
    /\ owner' = "guard" /\ since' = 0
    /\ UNCHANGED <<jobs, quick, offers, initial, left, held, done,
                   waiting, mutex, fast, observed, missed, inside>>

Unlock == /\ mutex # 0 /\ mutex' = 0
          /\ UNCHANGED <<jobs, quick, offers, initial, owner, since, left,
                         held, done, waiting, fast, observed, missed, inside>>

Visit(a) ==
    /\ held[a] # 0 /\ (mutex # a \/ Mode = "locked")
    /\ inside' = (mutex = a)
    /\ done' = done \cup {held[a]} /\ held' = [held EXCEPT ![a] = 0]
    /\ UNCHANGED <<jobs, quick, offers, initial, owner, since, left,
                   waiting, mutex, fast, observed, missed>>

Next == Local \/ Restore \/ Help \/ Observe \/ Guard \/ Unlock
        \/ (\E a \in Actors: Visit(a)) \/ UNCHANGED vars

Copies(j) == (IF j <= left THEN 1 ELSE 0)
             + Cardinality({a \in Actors: held[a] = j})
             + (IF j \in done THEN 1 ELSE 0)
Goal ==
    /\ \A j \in 1..jobs: Copies(j) = 1
    /\ ~inside /\ ~missed
    /\ since = (IF owner # "aside" THEN 0 ELSE IF fast THEN 2 ELSE initial)
    /\ (fast => quick /\ offers = 0)
    /\ (owner = "local" => ~Eligible)
    \* Reachability controls. A worker can serve while the other holds
    \* a different guest. Old observations can reclaim a new publication.
    /\ (Mode = "pair" => held # <<2, 1>>)
    /\ (Mode = "reclaim" => ~(observed = 1 /\ fast /\ owner = "guard"
                              /\ left > 0 /\ waiting = {}))
===========================================================================
