--------------------------- MODULE QuietTable ---------------------------
EXTENDS Naturals, FiniteSets
CONSTANT Mode
VARIABLES seats, count, phase, waiting, timer, bell, workers
vars == <<seats, count, phase, waiting, timer, bell, workers>>

\* One grouped watch, two places, two workers. A busy place stays occupied.
\* Partial also represents uploads and closing seats. Table updates and
\* the snapshot hold the same mutex. The waiting flag and bell do not.
Ids == 1..2
Full == \A i \in Ids : seats[i] # "vacant"
Idle == {i \in Ids : seats[i] = "idle"}
Pending == \E w \in Ids : workers[w] # "free"

Init == /\ seats = [i \in Ids |-> "busy"] /\ count = 0
        /\ phase = "run" /\ waiting = FALSE /\ timer = FALSE
        /\ bell = FALSE /\ workers = [w \in Ids |-> "free"]

\* Only the running watch can refill or call a parked idle guest. A new
\* connection with no bytes has a finite stamp even before the first GET.
Take(i) == /\ phase = "run" /\ seats[i] \in {"idle", "partial"}
           /\ seats' = [seats EXCEPT ![i] = "busy"]
           /\ count' = IF i \in Idle /\ Mode # "withdraw" THEN count - 1 ELSE count
           /\ UNCHANGED <<phase, waiting, timer, bell, workers>>
Fill(i) == /\ phase = "run" /\ seats[i] = "vacant"
           /\ seats' = [seats EXCEPT ![i] = "idle"] /\ count' = count + 1
           /\ UNCHANGED <<phase, waiting, timer, bell, workers>>

\* put_back publishes under the lock. Flag check and wake can both lag.
\* A departure keeps its original notification. Ignore any extra wake
\* from an earlier request deadline, so it cannot hide a missing ring.
Put(w,i,s) ==
    /\ seats[i] = "busy" /\ workers[w] = "free"
    /\ seats' = [seats EXCEPT ![i] = s]
    /\ count' = IF s = "idle" \/ (Mode = "partial" /\ s = "partial")
                THEN count + 1 ELSE count
    /\ LET first == count = 0 /\ count' > 0 /\ Mode # "ignore"
           notify == Full /\ (first \/ s = "vacant")
       IN workers' = [workers EXCEPT ![w] = IF notify THEN "check" ELSE "free"]
    /\ UNCHANGED <<phase, waiting, timer, bell>>

Check(w) == /\ workers[w] = "check"
            /\ workers' = [workers EXCEPT ![w] = IF waiting THEN "ring" ELSE "free"]
            /\ UNCHANGED <<seats, count, phase, waiting, timer, bell>>

Ring(w) == /\ workers[w] = "ring"
           /\ workers' = [workers EXCEPT ![w] = "free"]
           /\ bell' = (bell \/ Mode # "pulse" \/ phase = "poll")
           /\ UNCHANGED <<seats, count, phase, waiting, timer>>

Announce == /\ phase = "run" /\ phase' = "inspect"
            /\ waiting' = (Mode # "late")
            /\ UNCHANGED <<seats, count, timer, bell, workers>>
Snapshot == /\ phase = "inspect" /\ phase' = "armed"
            /\ timer' = (Full /\ count > 0)
            /\ UNCHANGED <<seats, count, waiting, bell, workers>>
Sleep == /\ phase = "armed" /\ phase' = "poll" /\ waiting' = TRUE
         /\ UNCHANGED <<seats, count, timer, bell, workers>>
\* An unrelated event can also return the poll. There is no fairness
\* assumption. A worker that owes a ring is not assumed to run on time.
Return == /\ phase = "poll" /\ phase' = "run" /\ waiting' = FALSE
          /\ timer' = FALSE /\ bell' = FALSE
          /\ UNCHANGED <<seats, count, workers>>

Next == Announce \/ Snapshot \/ Sleep \/ Return
        \/ (\E i \in Ids : Take(i) \/ Fill(i) \/ Check(i) \/ Ring(i))
        \/ (\E i,w \in Ids, s \in {"idle","partial","vacant"} : Put(w,i,s))
        \/ UNCHANGED vars

NeedsWake == phase = "poll" /\ Full /\ count > 0 /\ ~timer
Goal == /\ count = Cardinality(Idle)
        /\ (NeedsWake => bell \/ Pending)
        /\ (Mode = "witness" => ~(NeedsWake /\ bell /\ ~Pending /\ count = 2))
============================================================================
