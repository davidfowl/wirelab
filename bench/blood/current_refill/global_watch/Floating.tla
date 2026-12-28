----------------------------- MODULE Floating -----------------------------
EXTENDS Naturals, FiniteSets
CONSTANT Mode
VARIABLES ready, aside, mutex, job, held, done, fresh, inside, room
vars == <<ready, aside, mutex, job, held, done, fresh, inside, room>>

\* Room 1 has one last ready job. Helpers 1 and 2 each already have
\* a hint containing only the room index. Actor 3 is a local worker
\* or watchdog taking the whole watch. Model one attempt each, with
\* possible publication of one new job. No shutdown, fairness or time.
Actors == 1..3
Init == /\ ready = Actors /\ aside = TRUE /\ mutex = 0 /\ job = 1
        /\ held = [a \in Actors |-> 0] /\ done = {}
        /\ fresh = FALSE /\ inside = FALSE /\ room = 1

\* One serialized pop. An absent or empty watch yields no job.
Take(a) == /\ mutex = 0 /\ a \in ready
           /\ mutex' = a /\ ready' = ready \ {a}
           /\ aside' = (aside /\ a # 3)
           /\ held' = [held EXCEPT ![a] =
                 IF ~aside \/ job = 0 THEN 0
                 ELSE IF a # 3 /\ Mode = "stale" THEN 1 ELSE job]
           /\ job' = IF a # 3 /\ Mode = "copy" THEN job ELSE 0
           /\ UNCHANGED <<done, fresh, inside, room>>

Unlock == /\ mutex # 0 /\ mutex' = 0
          /\ UNCHANGED <<ready, aside, job, held, done, fresh, inside, room>>

\* Others can take the mutex while a visit runs. Only visiting under
\* one's own lock is forbidden. A visit consumes the work token once.
Visit(a) == /\ held[a] # 0 /\ (mutex # a \/ Mode = "locked")
            /\ inside' = (mutex = a)
            /\ room' = IF a # 3 /\ Mode = "wrong" THEN 2 ELSE 1
            /\ done' = done \cup {held[a]}
            /\ held' = [held EXCEPT ![a] = 0]
            /\ UNCHANGED <<ready, aside, mutex, job, fresh>>

\* No new hints. A stale room index is permitted to find this new job.
Publish == /\ ~aside /\ mutex = 0 /\ held[3] = 0 /\ ~fresh
           /\ fresh' = TRUE /\ aside' = TRUE /\ job' = 2
           /\ UNCHANGED <<ready, mutex, held, done, inside, room>>

Next == (\E a \in Actors: Take(a) \/ Visit(a))
        \/ Unlock \/ Publish \/ UNCHANGED vars

Copies(j) == (IF job = j THEN 1 ELSE 0)
             + Cardinality({a \in Actors: held[a] = j})
             + (IF j \in done THEN 1 ELSE 0)

Goal == /\ Copies(1) = 1 /\ Copies(2) = (IF fresh THEN 1 ELSE 0)
        /\ (~aside => job = 0) /\ ~inside /\ room = 1
        \* Reachability control, not a policy against useful stale hints.
        /\ (Mode = "witness" => done # {2})
===========================================================================
