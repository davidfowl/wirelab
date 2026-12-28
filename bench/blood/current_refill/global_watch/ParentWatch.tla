--------------------------- MODULE ParentWatch ---------------------------
EXTENDS Naturals, Sequences, FiniteSets
CONSTANT Mode
VARIABLES workers, todo, done, starts, forks, caller, childRan
vars == <<workers, todo, done, starts, forks, caller, childRan>>

\* One independent run_room after the separate watchdog fork. Pending
\* room_workers calls are <<index, count, on original caller>>. Only
\* the leaf startup decision is modeled. "done" means reached that
\* decision, not worker termination or successful poll creation.
Indices == 0..(workers - 1)
Init == /\ workers \in 1..8
        /\ todo = {<<0, workers, TRUE>>} /\ done = {}
        /\ starts = <<>> /\ forks = 0
        /\ caller = workers /\ childRan = FALSE

\* No join until after the upper recursive call. The lower half may
\* remain completely unscheduled. Odd remainders stay with the upper.
Allowed(t) == ~(Mode = "joinFirst" /\ t[3] /\ forks > 0 /\ ~childRan)
Split(t) ==
    LET half == t[2] \div 2
        lower == <<t[1], half, t[3] /\ Mode = "swap">>
        upper == <<t[1] + half, IF Mode = "truncate" THEN half ELSE t[2] - half,
                   t[3] /\ Mode # "swap">>
    IN /\ t[2] > 1 /\ forks' = forks + 1
       /\ todo' = (todo \ {t}) \cup {lower, upper}
       /\ UNCHANGED <<done, caller, starts>>

Old == Mode \in {"old", "oldDelayed"}
Founder(i) == IF Old THEN i = 0
              ELSE IF Mode = "missing" THEN i = workers
              ELSE i + 1 = workers \/ (Mode = "both" /\ i = 0)
Leaf(t) ==
    /\ t[2] = 1 /\ todo' = todo \ {t}
    /\ done' = done \cup {t[1]}
    /\ caller' = IF t[3] THEN t[1] ELSE caller
    /\ starts' = IF Founder(t[1]) THEN Append(starts, t[1]) ELSE starts
    /\ UNCHANGED forks

Step(t) == /\ Allowed(t) /\ (Split(t) \/ Leaf(t))
           /\ childRan' = (childRan \/ ~t[3])
           /\ UNCHANGED workers
Next == (\E t \in todo: Step(t)) \/ UNCHANGED vars

\* Every leaf is still represented exactly once. A fork adds one
\* future worker, not a separate task to start the watch.
Range(t) == t[1]..(t[1] + t[2] - 1)
Partition ==
    /\ done \subseteq Indices
    /\ \A t \in todo: t[2] > 0 /\ Range(t) \subseteq Indices
    /\ \A i \in Indices:
        Cardinality({t \in todo: i \in Range(t)}) = (IF i \in done THEN 0 ELSE 1)
    /\ Cardinality(todo) + Cardinality(done) = forks + 1 /\ forks < workers

\* The original caller always has its own next step to the last leaf.
\* This is an enabledness check. Nothing requires it to be scheduled.
CallerPath ==
    IF caller = workers THEN \E t \in todo: t[3] /\ Allowed(t)
    ELSE caller + 1 = workers /\ (Old \/ Len(starts) = 1)
Delayed == workers = 8 /\ caller = 7 /\ ~childRan
Goal ==
    /\ Partition /\ CallerPath
    /\ Len(starts) <= 1
    /\ (todo = {} => done = Indices /\ Len(starts) = 1)
    \* Same three forks and one leaf, different startup decision.
    /\ (Mode = "newDelayed" => ~(Delayed /\ starts = <<7>>))
    /\ (Mode = "oldDelayed" => ~(Delayed /\ starts = <<>>))
    /\ (Mode = "odd" => ~(workers = 5 /\ todo = {} /\ starts = <<4>>))
============================================================================
