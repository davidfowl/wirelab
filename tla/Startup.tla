--------------------------- MODULE Startup ---------------------------
EXTENDS Naturals
CONSTANT Fault
VARIABLES mode, workers, launched, phase, locked, entered, monitoring, exited, joined
setup == <<mode, workers>>
vars == <<mode, workers, launched, phase, locked, entered, monitoring, exited, joined>>

\* start_workers in src/rattle/src/phase.rs. Thread 0 is the caller.
\* Children may be scheduled in any order after spawn_scoped succeeds.
Graceful == mode = "graceful"
Required == IF Graceful THEN workers ELSE workers - 1
Children == 1..launched
Pool == IF Graceful THEN 1..workers ELSE 0..(workers - 1)
Init == /\ mode \in {"ordinary", "graceful"} /\ workers \in 1..8
        /\ launched = 0 /\ monitoring = FALSE
        /\ phase = "launch" /\ locked = TRUE
        /\ entered = {} /\ exited = {} /\ joined = {}

Pending == phase = "launch" /\ launched < Required
Spawn == /\ Pending /\ launched' = launched + 1
         /\ UNCHANGED <<setup,phase,locked,entered,monitoring,exited,joined>>
Publish == /\ phase = "launch" /\ launched = Required
           /\ phase' = "ready" /\ locked' = FALSE
           /\ UNCHANGED <<setup,launched,entered,monitoring,exited,joined>>
Enter == /\ \E i \in Children \ entered :
                /\ (~locked /\ phase = "ready") \/ (Fault = "early" /\ Pending)
                /\ entered' = entered \cup {i}
         /\ UNCHANGED <<setup,launched,phase,locked,monitoring,exited,joined>>

\* on_ready runs independently of child scheduling. In graceful mode
\* thread 0 enters shutdown.rs's monitor and never owns a worker slot.
Caller == /\ phase = "ready" /\ ~locked /\ ~monitoring /\ 0 \notin entered
          /\ monitoring' = Graceful
          /\ entered' = IF Graceful THEN entered ELSE entered \cup {0}
          /\ UNCHANGED <<setup,launched,phase,locked,exited,joined>>

\* Builder and spawn errors have the same effect. Dropping the guard
\* leaves readiness false before the enclosing scope joins its children.
Fail == /\ Pending /\ phase' = "joining" /\ locked' = (Fault = "hold")
        /\ UNCHANGED <<setup,launched,entered,monitoring,exited,joined>>
Exit == /\ phase = "joining" /\ ~locked
        /\ \E i \in Children \ (entered \cup exited) : exited' = exited \cup {i}
        /\ UNCHANGED <<setup,launched,phase,locked,entered,monitoring,joined>>
Join == /\ phase = "joining"
        /\ \E i \in exited \ joined : joined' = joined \cup {i}
        /\ UNCHANGED <<setup,launched,phase,locked,entered,monitoring,exited>>
Return == /\ phase = "joining" /\ (joined = Children \/ Fault = "skip")
          /\ phase' = "returned"
          /\ UNCHANGED <<setup,launched,locked,entered,monitoring,exited,joined>>

\* Success stops at entry to the workers and caller callback. Fairness
\* applies only to the finite startup steps, never to accept or shutdown.
Done == (phase = "ready" /\ entered = Pool /\ monitoring = Graceful) \/ phase = "returned"
Work == Spawn \/ Publish \/ Enter \/ Caller \/ Fail \/ Exit \/ Join \/ Return
Next == Work \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)
Ready == (entered # {} \/ monitoring) => (phase = "ready" /\ ~locked /\ launched = Required)
Roles == entered \subseteq Pool /\ (monitoring => Graceful)
Joined == phase = "returned" => (exited = Children /\ joined = Children)
Progress == <>Done
=====================================================================
