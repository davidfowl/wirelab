---------------------------- MODULE FourGuests ----------------------------
EXTENDS Naturals, Sequences, FiniteSets
CONSTANT Mode
VARIABLES size, due, offset, box, closed, first, held, count, served
vars == <<size, due, offset, box, closed, first, held, count, served>>

\* Rooms 0 and 3 have 16 ready guests each. Local owners took 16 and
\* 32. They alone pop until publication. Offers target 0,1 and 3,0.
\* Track only the shared receiver (0); other inboxes stay queued.
\* size < 15 injects a short stack at room 0 for one defensive attempt
\* outside the normal budget, with no competing donor.
Rooms == {0,3}
Workers == 0..3
Limit(d) == IF size = 15 THEN 2 ELSE IF d = 0 THEN 1 ELSE 0
Base(d) == IF d = 0 THEN 0 ELSE 16
Top(d) == IF d = 0 THEN size ELSE IF size = 15 THEN 31 ELSE 16
Stack(g,n) == [k \in 1..n |-> g+1-k]
Items(xs) == {xs[k] : k \in 1..Len(xs)}
All == UNION { (Base(d)+1)..Top(d) : d \in Rooms }
Room(g) == IF g > 16 THEN 3 ELSE 0
Init ==
    /\ size \in {0,1,2,3,15}
    /\ due = [d \in Rooms |-> Stack(Top(d), Top(d)-Base(d))]
    /\ offset = [d \in Rooms |-> 0]
    /\ box = [i \in Workers |-> <<>>] /\ closed = FALSE
    /\ first = 0 /\ held = <<>> /\ count = 0 /\ served = {}

\* Abstract the private pops and restoration at the try_send point.
\* Stacks use pop order, so pushing back in reverse prepends the packet.
Offer(d) ==
    LET i == (d + offset[d]) % 4
        xs == due[d]
        n == IF Len(xs) < 4 THEN Len(xs) ELSE 4
        packet == SubSeq(xs,1,n)
        rest == SubSeq(xs,n+1,Len(xs))
        ok == n = 4 /\ ~(i = 0 /\ closed) /\ box[i] = <<>>
        flip == (n < 4 /\ Mode = "short") \/
                (i = 0 /\ n = 4 /\ (IF closed THEN Mode = "closed" ELSE Mode = "full"))
        restored == IF flip THEN [k \in 1..n |-> packet[n+1-k]] ELSE packet
    IN /\ offset[d] < Limit(d)
       /\ offset' = [offset EXCEPT ![d] = @ + 1]
       /\ due' = [due EXCEPT ![d] =
             IF ok THEN (IF Mode = "copy" THEN xs ELSE rest) ELSE restored \o rest]
       /\ box' = IF ok THEN [box EXCEPT ![i] = packet] ELSE box
       /\ UNCHANGED <<size, closed, first, held, count, served>>

Close == /\ ~closed /\ closed' = TRUE
         /\ UNCHANGED <<size, due, offset, box, first, held, count, served>>
Take ==
    /\ first = 0 /\ box[0] # <<>>
    /\ first' = Head(box[0]) /\ held' = box[0] /\ box' = [box EXCEPT ![0] = <<>>]
    /\ UNCHANGED <<size, due, offset, closed, count, served>>
Visit ==
    /\ held # <<>>
    /\ served' = served \cup {IF Mode = "wrong" THEN held[Len(held)] ELSE Head(held)}
    /\ held' = Tail(held) /\ count' = count+1
    /\ UNCHANGED <<size, due, offset, box, closed, first>>

\* A published watch may yield one more guest at a time. Combine a
\* successful borrow and visit. Any refusal can end this turn instead.
Borrow ==
    LET d == Room(first)
    IN /\ first # 0 /\ offset[d] = Limit(d) /\ due[d] # <<>>
       /\ held = <<>> \/ Mode = "early"
       /\ count < (IF Mode = "extra" THEN 9 ELSE 8)
       /\ served' = served \cup {Head(due[d])}
       /\ due' = [due EXCEPT ![d] = Tail(@)] /\ count' = count+1
       /\ UNCHANGED <<size, offset, box, closed, first, held>>
Finish ==
    /\ first # 0 /\ held = <<>> /\ first' = 0 /\ count' = 0
    /\ UNCHANGED <<size, due, offset, box, closed, held, served>>
Next == (\E d \in Rooms: Offer(d)) \/ Close \/ Take \/ Visit \/ Borrow \/ Finish
        \/ UNCHANGED vars

Goal ==
    /\ All = served \cup Items(held) \cup (UNION {Items(due[d]) : d \in Rooms})
             \cup (UNION {Items(box[i]) : i \in Workers})
    /\ Cardinality(All) = Cardinality(served) + Len(held) + Len(due[0]) + Len(due[3])
                           + Len(box[0]) + Len(box[1]) + Len(box[2]) + Len(box[3])
    /\ \A d \in Rooms: due[d] = Stack(Base(d)+Len(due[d]), Len(due[d]))
    /\ \A i \in Workers: box[i] = <<>> \/ box[i] = Stack(Head(box[i]),4)
    /\ count <= 8
    /\ first # 0 =>
        LET n == IF count < 4 THEN count ELSE 4
        IN /\ held = Stack(first-n, 4-n)
           /\ Items(Stack(first,n)) \subseteq served
    \* Full 0 restores 15..12 before 1 accepts. The second packet can
    \* also arrive during the first visit. Four more borrows are possible.
    /\ (Mode = "retry" => ~(~closed /\ box[0] = Stack(27,4) /\ box[1] = Stack(15,4)))
    /\ (Mode = "race" => ~(first = 15 /\ count = 1 /\ box[0] = Stack(27,4)))
    /\ (Mode = "eight" => count < 8)
===========================================================================
