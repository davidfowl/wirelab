------------------------------- MODULE Pair -------------------------------
EXTENDS Naturals, Sequences, FiniteSets
CONSTANT Mode
VARIABLES ready, jobs, lock, held, served, covered
vars == <<ready, jobs, lock, held, served, covered>>

\* Two helpers and one local worker each attempt one take. The local
\* worker can take just one guest. All three can serve concurrently.
Actors == 1..3
Init == /\ ready = Actors /\ jobs = <<1,2,3>> /\ lock = 0
        /\ held = [a \in Actors |-> <<>>] /\ served = <<>> /\ covered = FALSE

Take(a) ==
    /\ a \in ready /\ lock = 0
    /\ LET n == IF a # 3 /\ Len(jobs) >= 2 THEN 2
                ELSE IF jobs = <<>> THEN 0 ELSE 1
           part == SubSeq(jobs, 1, n)
       IN /\ held' = [held EXCEPT ![a] =
                 IF Mode = "swap" /\ n = 2 THEN <<part[2],part[1]>> ELSE part]
          /\ jobs' = SubSeq(jobs, (IF Mode = "copy" /\ n = 2 THEN 2 ELSE n+1), Len(jobs))
    /\ ready' = ready \ {a} /\ lock' = a
    /\ UNCHANGED <<served, covered>>

Unlock == /\ lock # 0 /\ lock' = 0
          /\ UNCHANGED <<ready, jobs, held, served, covered>>

Visit(a) ==
    /\ held[a] # <<>> /\ (lock # a \/ Mode = "locked")
    /\ served' = Append(served, Head(held[a]))
    /\ held' = [held EXCEPT ![a] = IF Mode = "drop" THEN <<>> ELSE Tail(@)]
    /\ covered' = (lock = a)
    /\ UNCHANGED <<ready, jobs, lock>>

Next == (\E a \in Actors: Take(a) \/ Visit(a)) \/ Unlock \/ UNCHANGED vars
Count(q,j) == Cardinality({i \in DOMAIN q : q[i] = j})
Goal == /\ ~covered
        /\ \A j \in Actors: Count(jobs,j) + Count(served,j) + Count(held[1],j)
                            + Count(held[2],j) + Count(held[3],j) = 1
        /\ \A a \in Actors: Len(held[a]) = 2 => held[a][1] < held[a][2]
        /\ (Mode = "witness" => served # <<3,1,2>>)
===========================================================================
