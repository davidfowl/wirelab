---------------------------- MODULE DirectGuest ----------------------------
EXTENDS Naturals, FiniteSets
CONSTANT Mode
VARIABLES step, top, box, held, served, closed, joined, drained, borrowed
vars == <<step, top, box, held, served, closed, joined, drained, borrowed>>

\* Two concurrent quick batches. Guest IDs 1..8 and 9..40 name the
\* original stacks in order. Local workers already own 8 and 40 and
\* never offer them. The remaining stack in each room is a prefix.
Donors == {0, 3}
Workers == 0..3
Ready(d) == IF d = 0 THEN 8 ELSE 32
Limit(d) == Ready(d) \div 8
Published(d) == step[d] = Limit(d) + 1
Empty == [i \in Workers |-> 0]
Init == /\ step = [d \in Donors |-> 0]
        /\ top = [d \in Donors |-> IF d = 0 THEN 7 ELSE 39]
        /\ box = Empty /\ held = Empty /\ served = {}
        /\ closed = 0 /\ joined = FALSE /\ drained = {} /\ borrowed = 0

\* Private pop, nonblocking send, and restoration of the exact top on
\* refusal linearize together. Interleave between individual attempts.
Offer(d) ==
    LET i == (d + step[d]) % 4
        ok == i >= closed /\ box[i] = 0
        lose == IF i < closed THEN Mode = "loseClosed" ELSE Mode = "loseFull"
        g == top[d]
    IN /\ step[d] < Limit(d)
       /\ step' = [step EXCEPT ![d] = @ + 1]
       /\ box' = IF ok THEN [box EXCEPT ![i] = IF Mode = "wrong" THEN g - 1 ELSE g] ELSE box
       /\ top' = [top EXCEPT ![d] =
              IF ok THEN (IF Mode = "copy" THEN g ELSE g - 1)
              ELSE IF lose THEN g - 1 ELSE g]
       /\ UNCHANGED <<held, served, closed, joined, drained, borrowed>>

Publish(d) ==
    /\ step[d] = Limit(d)
    /\ step' = [step EXCEPT ![d] = @ + 1]
    /\ UNCHANGED <<top, box, held, served, closed, joined, drained, borrowed>>

\* Each worker receives only from its own box. While the worker holds
\* a guest, another donor may already have refilled the same box.
Take(i) ==
    /\ ~joined /\ held[i] = 0 /\ box[i] # 0
    /\ held' = [held EXCEPT ![i] = box[i]]
    /\ box' = [box EXCEPT ![i] = 0]
    /\ UNCHANGED <<step, top, served, closed, joined, drained, borrowed>>

Visit(i) ==
    /\ held[i] # 0
    /\ served' = served \cup {held[i]}
    /\ held' = [held EXCEPT ![i] = 0]
    /\ UNCHANGED <<step, top, box, closed, joined, drained, borrowed>>

\* Only worker 3 models continuation. Its sole possible direct guest
\* is 39. Abstract a successful serialized borrow and visit in one step.
\* Other helpers take zero extra guests. No later generation or retake.
Borrow ==
    /\ ~joined /\ Published(3)
    /\ 39 \in served \/ (Mode = "early" /\ held[3] = 39)
    /\ borrowed < (IF Mode = "extra" THEN 8 ELSE 7)
    /\ borrowed' = borrowed + 1
    /\ served' = served \cup {top[3]}
    /\ top' = [top EXCEPT ![3] = @ - 1]
    /\ UNCHANGED <<step, box, held, closed, joined, drained>>

Close == /\ closed < 4 /\ closed' = closed + 1
         /\ UNCHANGED <<step, top, box, held, served, joined, drained, borrowed>>

\* Close boxes in order. Receivers may still take queued messages up
\* to join. Join assumes all outstanding visits and publications finish.
Join == /\ ~joined /\ closed = 4 /\ held = Empty /\ (\A d \in Donors: Published(d))
        /\ joined' = TRUE
        /\ UNCHANGED <<step, top, box, held, served, closed, drained, borrowed>>

Drain(i) ==
    /\ joined \/ (Mode = "premature" /\ closed = 4)
    /\ box[i] # 0
    /\ drained' = drained \cup {box[i]}
    /\ box' = [box EXCEPT ![i] = 0]
    /\ UNCHANGED <<step, top, held, served, closed, joined, borrowed>>

Next == Close \/ Join \/ Borrow \/ (\E d \in Donors: Offer(d) \/ Publish(d))
        \/ (\E i \in Workers: Take(i) \/ Visit(i) \/ Drain(i)) \/ UNCHANGED vars

Active(a) == {i \in Workers: a[i] # 0}
Guests(a) == {a[i]: i \in Active(a)}
Removed == ((top[0]+1)..7) \cup ((top[3]+1)..39)
Goal ==
    /\ Removed = Guests(box) \cup Guests(held) \cup served \cup drained
    /\ Cardinality(Removed) = Cardinality(Active(box)) + Cardinality(Active(held))
                              + Cardinality(served) + Cardinality(drained)
    /\ drained # {} => joined
    /\ borrowed <= 7
    /\ borrowed > 0 => Published(3) /\ 39 \in served
    \* Witness both refusals of box 0 and successful retry of 38 at 1.
    /\ (Mode = "full" => ~(closed = 0 /\ box[0] = 7 /\ box[1] = 38))
    /\ (Mode = "closed" => ~(closed = 1 /\ step[0] = 0 /\ box[1] = 38))
    /\ (Mode = "overlap" => ~(held[0] = 7 /\ box[0] = 38))
    /\ (Mode = "cleanup" => ~(joined /\ Cardinality(drained) = 4))
    /\ (Mode = "eight" => borrowed < 7)
=============================================================================
