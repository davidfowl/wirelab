--------------------------- MODULE Startup ---------------------------
EXTENDS Naturals
CONSTANT Fault
VARIABLES mode, workers, launched, phase, locked, entered, keeping, monitoring, exited, joined
setup == <<mode, workers>>
vars == <<mode, workers, launched, phase, locked, entered, keeping, monitoring, exited, joined>>

\* start_workers in src/rattle/src/phase.rs. Thread 0 is the caller.
\* Children may be scheduled in any order after spawn_scoped succeeds.
\* The role control restores the old arrangement for the current public API.
CallerWorks == mode = "legacy" \/ (mode = "ordinary" /\ Fault = "role")
Required == IF CallerWorks THEN workers - 1 ELSE workers
Children == 1..launched
\* Specify the promised worker identities independently of the launch code.
Pool == IF mode = "legacy" THEN 0..(workers - 1) ELSE 1..workers
Init == /\ mode \in {"ordinary", "graceful", "legacy"} /\ workers \in 1..8
        /\ launched = 0 /\ keeping = FALSE /\ monitoring = FALSE
        /\ phase = "launch" /\ locked = TRUE
        /\ entered = {} /\ exited = {} /\ joined = {}

Pending == phase = "launch" /\ launched < Required
Spawn == /\ Pending /\ launched' = launched + 1
         /\ UNCHANGED <<setup,phase,locked,entered,keeping,monitoring,exited,joined>>
Publish == /\ phase = "launch" /\ launched = Required
           /\ phase' = "ready" /\ locked' = FALSE
           /\ UNCHANGED <<setup,launched,entered,keeping,monitoring,exited,joined>>
Enter == /\ \E i \in Children \ entered :
                /\ (~locked /\ phase = "ready") \/ (Fault = "early" /\ Pending)
                /\ entered' = entered \cup {i}
         /\ UNCHANGED <<setup,launched,phase,locked,keeping,monitoring,exited,joined>>

\* Both current listeners give thread 0 the room. In shutdown.rs it
\* monitors grace as well. Only the historical pool ran worker 0 here.
Caller == /\ phase = "ready" /\ ~locked /\ ~keeping /\ 0 \notin entered
          /\ keeping' = ~CallerWorks /\ monitoring' = (mode = "graceful")
          /\ entered' = IF CallerWorks THEN entered \cup {0} ELSE entered
          /\ UNCHANGED <<setup,launched,phase,locked,exited,joined>>

\* Builder and spawn errors have the same effect. Dropping the guard
\* leaves readiness false before the enclosing scope joins its children.
Fail == /\ Pending /\ phase' = "joining" /\ locked' = (Fault = "hold")
        /\ UNCHANGED <<setup,launched,entered,keeping,monitoring,exited,joined>>
Exit == /\ phase = "joining" /\ ~locked
        /\ \E i \in Children \ (entered \cup exited) : exited' = exited \cup {i}
        /\ UNCHANGED <<setup,launched,phase,locked,entered,keeping,monitoring,joined>>
Join == /\ phase = "joining"
        /\ \E i \in exited \ joined : joined' = joined \cup {i}
        /\ UNCHANGED <<setup,launched,phase,locked,entered,keeping,monitoring,exited>>
Return == /\ phase = "joining" /\ (joined = Children \/ Fault = "skip")
          /\ phase' = "returned"
          /\ UNCHANGED <<setup,launched,locked,entered,keeping,monitoring,exited,joined>>

\* Success stops at entry to the workers and caller callback. Fairness
\* applies only to the finite startup steps, never to accept or shutdown.
Done == (phase = "ready" /\ Children \subseteq entered /\ (keeping \/ 0 \in entered)) \/ phase = "returned"
Work == Spawn \/ Publish \/ Enter \/ Caller \/ Fail \/ Exit \/ Join \/ Return
Next == Work \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)
Ready == (entered # {} \/ keeping \/ monitoring) => (phase = "ready" /\ ~locked /\ launched = Required)
Roles == /\ (phase = "ready" => Children = Pool \ {0})
         /\ entered \subseteq Pool /\ (keeping => mode # "legacy")
         /\ monitoring = (keeping /\ mode = "graceful")
Joined == phase = "returned" => (exited = Children /\ joined = Children)
Progress == <>Done
=====================================================================
