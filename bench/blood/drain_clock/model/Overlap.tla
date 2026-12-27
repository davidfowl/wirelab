---------------------------- MODULE Overlap ----------------------------
EXTENDS Naturals, Sequences
CONSTANT Fault
VARIABLES tick, queue, arrived, cancelled, outside, generation, seen,
          first, second, phase, positives
vars == <<tick, queue, arrived, cancelled, outside, generation, seen,
          first, second, phase, positives>>

\* Each tick is a scan opportunity. Carried samples are >= 25 ms apart.
\* The protected owners already qualify. Peer 3 is a late arrival.
Init ==
    /\ tick = 1 /\ queue \in {<<1>>, <<1,2>>}
    /\ arrived = 0 /\ cancelled = FALSE /\ outside = FALSE
    /\ generation = 0 /\ seen = 0 /\ phase = "scan"
    /\ first = 0 /\ second = 0 /\ positives = 0

Done == tick = 8
Ready == ~Done /\ phase = "scan"
Arrive ==
    /\ (Ready \/ phase = "poll") /\ queue = <<>> /\ arrived = 0
    /\ arrived' = tick /\ queue' = <<3>>
    /\ UNCHANGED <<tick,cancelled,outside,generation,seen,first,second,phase,positives>>
Cancel ==
    /\ Ready /\ ~cancelled /\ queue # <<>>
    /\ cancelled' = TRUE /\ queue' = Tail(queue)
    /\ UNCHANGED <<tick,arrived,outside,generation,seen,first,second,phase,positives>>
\* Another owner leaves and the watcher fills that seat between scans.
\* The next sample still sees a full table, but the generation changed.
Depart ==
    /\ Ready /\ ~outside /\ queue # <<>>
    /\ outside' = TRUE /\ generation' = generation + 1
    /\ queue' = Tail(queue) /\ positives' = 0
    /\ UNCHANGED <<tick,arrived,cancelled,seen,first,second,phase>>

\* positives is an independent history counter. An unseen queue gap
\* does not reset it. Only an empty sample or external departure does.
Scan ==
    /\ Ready
    /\ LET demand == queue # <<>>
           valid == generation = seen \/ Fault = "generation"
           turn == valid /\ first # 0 /\ second # 0 /\ tick >= first + 2
                   /\ (demand \/ Fault = "cached")
       IN /\ positives' = IF demand THEN positives + 1 ELSE 0
          /\ phase' = IF turn THEN "accept" ELSE "scan"
          /\ tick' = IF turn THEN tick ELSE tick + 1
          /\ generation' = IF turn THEN generation + 1 ELSE generation
          /\ seen' = generation
          /\ LET pair ==
                    IF ~demand THEN IF Fault = "retain" THEN <<first,second>> ELSE <<0,0>>
                    ELSE IF ~valid \/ first = 0 THEN <<tick,0>>
                    ELSE IF turn THEN <<second,tick>> ELSE <<first,tick>>
             IN first' = pair[1] /\ second' = pair[2]
    /\ UNCHANGED <<queue,arrived,cancelled,outside>>

\* A replacement can arrive after accept but before the immediate poll.
Refill ==
    /\ phase = "accept" /\ queue # <<>>
    /\ queue' = Tail(queue) /\ phase' = "poll"
    /\ UNCHANGED <<tick,arrived,cancelled,outside,generation,first,second,positives,seen>>

\* Full again. The guard may retain two samples, never add another.
Poll ==
    /\ phase = "poll"
    /\ LET keep == queue # <<>> \/ Fault = "poll"
       IN /\ first' = IF keep THEN first ELSE 0
          /\ second' = IF keep THEN second ELSE 0
    /\ positives' = IF queue = <<>> THEN 0 ELSE positives
    /\ seen' = seen + 1 /\ tick' = tick + 1 /\ phase' = "scan"
    /\ UNCHANGED <<queue,arrived,cancelled,outside,generation>>

Step == Arrive \/ Cancel \/ Depart \/ Scan \/ Refill \/ Poll
Spec == Init /\ [][Step \/ (Done /\ UNCHANGED vars)]_vars /\ WF_vars(Step)
Progress == <>Done
Sampled == phase = "accept" => queue # <<>> /\ positives >= 3 /\ seen + 1 = generation
Stable == Done /\ ~outside /\ ~cancelled /\ arrived = 0 => queue = <<>>

\* Negated reachability checks isolate two runs with the same first refill.
Replacement == phase = "accept" /\ queue = <<3>> /\ generation = 2 /\ ~outside /\ ~cancelled
NoInheritance == ~(Replacement /\ tick = 4 /\ arrived = 3)
NoRestart == ~(Replacement /\ tick = 6 /\ arrived = 4)
========================================================================
