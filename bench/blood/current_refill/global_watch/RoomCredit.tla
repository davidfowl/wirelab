---------------------------- MODULE RoomCredit ----------------------------
EXTENDS Naturals, Sequences, FiniteSets
CONSTANT Mode
VARIABLES top, phase, free, q, closed, joined, held, visiting, done
vars == <<top, phase, free, q, closed, joined, held, visiting, done>>

\* Reduction to two private donors, one credit each, one helper and
\* two attempts each. Guest stacks in pop order are 2,1 and 4,3.
\* After close and join a drainer uses the same receive/release path.
Rooms == 1..2
Room(g) == IF g <= 2 THEN 1 ELSE 2
Capacity == IF Mode = "small" THEN 1 ELSE 2
Init ==
    /\ top = <<2,4>> /\ phase = <<"ready","ready">> /\ free = <<1,1>>
    /\ q = <<>> /\ closed = FALSE /\ joined = FALSE
    /\ held = 0 /\ visiting = 0 /\ done = {}

\* Pop and failed restore are private, linearized at try_acquire.
\* A successful reservation can be delayed arbitrarily before sending.
Acquire(d) ==
    LET ok == free[d] > 0 \/ Mode = "ignore"
    IN /\ phase[d] = "ready" /\ top[d] > 2*d-2
       /\ top' = [top EXCEPT ![d] = IF ok \/ Mode = "drop" THEN @-1 ELSE @]
       /\ phase' = [phase EXCEPT ![d] = IF ok THEN "send" ELSE "stop"]
       /\ free' = [free EXCEPT ![d] = IF ok THEN 0 ELSE @]
       /\ UNCHANGED <<q, closed, joined, held, visiting, done>>
Send(d) ==
    LET ok == ~closed /\ Len(q) < Capacity
    IN /\ phase[d] = "send"
       /\ top' = [top EXCEPT ![d] = IF ok THEN @ ELSE @+1]
       /\ phase' = [phase EXCEPT ![d] = IF ok THEN "ready" ELSE "restore"]
       /\ q' = IF ok THEN Append(q,top[d]+1) ELSE q
       /\ free' = IF ok /\ Mode = "early" THEN [free EXCEPT ![d] = 1] ELSE free
       /\ UNCHANGED <<closed, joined, held, visiting, done>>
Cancel(d) ==
    /\ phase[d] = "restore" /\ phase' = [phase EXCEPT ![d] = "stop"]
    /\ free' = IF Mode = "leak" THEN free ELSE [free EXCEPT ![d] = 1]
    /\ UNCHANGED <<top, q, closed, joined, held, visiting, done>>
Receive ==
    /\ q # <<>> /\ held = 0 /\ visiting = 0
    /\ held' = Head(q) /\ q' = Tail(q)
    /\ UNCHANGED <<top, phase, free, closed, joined, visiting, done>>
Release ==
    LET d == IF Mode = "wrong" THEN 3-Room(held) ELSE Room(held)
        omit == IF joined THEN Mode = "drainLeak" ELSE Mode = "late"
    IN /\ held # 0
       /\ free' = IF omit THEN free ELSE [free EXCEPT ![d] = 1]
       /\ visiting' = IF joined THEN 0 ELSE held
       /\ done' = IF joined THEN done \cup {held} ELSE done
       /\ held' = 0
       /\ UNCHANGED <<top, phase, q, closed, joined>>
Visit ==
    /\ visiting # 0 /\ done' = done \cup {visiting} /\ visiting' = 0
    /\ UNCHANGED <<top, phase, free, q, closed, joined, held>>
Close ==
    /\ ~closed /\ closed' = TRUE
    /\ UNCHANGED <<top, phase, free, q, joined, held, visiting, done>>
Join ==
    /\ closed /\ ~joined /\ held = 0 /\ visiting = 0
    /\ \A d \in Rooms: phase[d] = "stop" \/ (phase[d] = "ready" /\ top[d] = 2*d-2)
    /\ joined' = TRUE
    /\ UNCHANGED <<top, phase, free, q, closed, held, visiting, done>>
Next == (\E d \in Rooms: Acquire(d) \/ Send(d) \/ Cancel(d))
        \/ Receive \/ Release \/ Visit \/ Close \/ Join \/ UNCHANGED vars

Bit(b) == IF b THEN 1 ELSE 0
Outside(d) == free[d] + Bit(phase[d] \in {"send","restore"}) +
              Bit(held # 0 /\ Room(held) = d)
Queued(d) == Cardinality({i \in 1..Len(q): Room(q[i]) = d})
Sending == {d \in Rooms: phase[d] = "send"}
Removed == (top[1]+1)..2 \cup (top[2]+1)..4
Goal ==
    /\ \A d \in Rooms: Outside(d) + Queued(d) = 1
    /\ Len(q) + Cardinality(Sending) <= Capacity
    /\ Removed = done \cup {top[d]+1 : d \in Sending} \cup {q[i] : i \in 1..Len(q)}
                 \cup ({held,visiting} \ {0})
    /\ Cardinality(Removed) = Cardinality(done) + Cardinality(Sending) + Len(q)
                               + Bit(held # 0) + Bit(visiting # 0)
    \* Reach the last available slot, concurrent pending and delayed
    \* credits, re-use during a visit, refusal, and post-join drain.
    /\ (Mode = "last" => ~(~closed /\ q = <<2>> /\ phase[2] = "send"))
    /\ (Mode = "delay" => ~(held = 2 /\ phase[2] = "send"))
    /\ (Mode = "reuse" => ~(visiting = 2 /\ q = <<1>>))
    /\ (Mode = "stop" => ~(~closed /\ phase[1] = "stop" /\ q = <<2>>))
    /\ (Mode = "drain" => ~(joined /\ held = 2))
=============================================================================
