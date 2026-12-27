---------------------------- MODULE IdlePool ----------------------------
EXTENDS Naturals, FiniteSets
CONSTANT KeepOne, AllowSkip
Workers == 1..2
Waiting == {"armed", "parked", "deferred"}
VARIABLES phase, free, job, stopping, delayed
vars == <<phase, free, job, stopping, delayed>>

\* Two workers have just served guests. One new arrival can race both
\* timeouts. No duration, scheduling bound or allocator behavior is modeled.
Init == /\ phase = [w \in Workers |-> "armed"] /\ free = 2
        /\ job = "future" /\ stopping = FALSE /\ delayed = FALSE

\* A timeout leaves the availability count before reclamation starts.
Timeout(w) ==
    /\ phase[w] = "armed"
    /\ (~KeepOne \/ free > 1)
    /\ phase' = [phase EXCEPT ![w] = "trimming"] /\ free' = free - 1
    /\ UNCHANGED <<job, stopping, delayed>>

\* A native worker denied cleanup stays counted but loses its timer.
\* Only taking and completing another job can rearm this worker.
Skip(w) ==
    /\ KeepOne /\ AllowSkip /\ free = 1 /\ phase[w] = "armed"
    /\ phase' = [phase EXCEPT ![w] = "deferred"]
    /\ UNCHANGED <<free, job, stopping, delayed>>

Returned(w) ==
    /\ phase[w] = "trimming"
    /\ phase' = [phase EXCEPT ![w] = "parked"] /\ free' = free + 1
    /\ UNCHANGED <<job, stopping, delayed>>

Arrive ==
    /\ job = "future" /\ job' = "queued" /\ delayed' = (free = 0)
    /\ UNCHANGED <<phase, free, stopping>>

Take(w) ==
    /\ job = "queued" /\ job' = "running" /\ phase[w] \in Waiting
    /\ phase' = [phase EXCEPT ![w] = "busy"] /\ free' = free - 1
    /\ UNCHANGED <<stopping, delayed>>

Reply(w) ==
    /\ phase[w] = "busy" /\ job' = "served"
    /\ phase' = [phase EXCEPT ![w] = "armed"] /\ free' = free + 1
    /\ UNCHANGED <<stopping, delayed>>

\* Stop can race dispatch, but the already queued job must drain.
Stop == /\ job # "future" /\ ~stopping /\ stopping' = TRUE
        /\ UNCHANGED <<phase, free, job, delayed>>

Exit(w) ==
    /\ stopping /\ job = "served" /\ phase[w] \in Waiting
    /\ phase' = [phase EXCEPT ![w] = "stopped"] /\ free' = free - 1
    /\ UNCHANGED <<job, stopping, delayed>>

Done == \A w \in Workers : phase[w] = "stopped"
Next == Arrive \/ Stop \/ (Done /\ UNCHANGED vars)
        \/ (\E w \in Workers : Timeout(w) \/ Skip(w) \/ Returned(w) \/ Take(w) \/ Reply(w) \/ Exit(w))

\* Weak fairness for the environment and continuously enabled worker
\* actions. Timeouts need not happen. Parked workers can take queued work.
Spec == /\ Init /\ [][Next]_vars /\ WF_vars(Arrive) /\ WF_vars(Stop)
        /\ \A w \in Workers :
             /\ WF_vars(Returned(w)) /\ WF_vars(Take(w))
             /\ WF_vars(Reply(w)) /\ WF_vars(Exit(w))

Accounting == free = Cardinality({w \in Workers : phase[w] \in Waiting})
Ownership == Cardinality({w \in Workers : phase[w] = "busy"}) =
             (IF job = "running" THEN 1 ELSE 0)
Progress == <>(job = "served" /\ stopping /\ Done)
AlwaysReady == ~delayed
NoDeferral == \A w \in Workers : phase[w] # "deferred"
=========================================================================
