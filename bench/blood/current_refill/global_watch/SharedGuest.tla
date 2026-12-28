---------------------------- MODULE SharedGuest ----------------------------
EXTENDS Naturals, Sequences, FiniteSets
CONSTANT Mode
VARIABLES scenario, top, tried, refused, closed, queue, held, served, fifo
vars == <<scenario, top, tried, refused, closed, queue, held, served, fifo>>

\* Two simultaneous 8-ready donors privately took 8 and 16, leaving
\* stacks 7..1 and 15..9 in pop order. Four attempts apiece. Model two
\* of four helpers. No borrowing, later batches or shutdown cleanup.
\* Assume linearizable bounded FIFO. Receive order need not be visit order.
IDs == 1..2
Both == scenario = "contend"
Init ==
    /\ scenario \in {"contend", "single", "packet"}
    /\ top = IF Both THEN <<7,15>> ELSE <<3,15>>
    /\ tried = IF Both THEN <<0,0>> ELSE <<4,0>>
    /\ refused = <<0,0>> /\ closed = FALSE
    /\ queue = IF Both THEN <<>> ELSE <<7,6,5,4>>
    /\ held = <<<<>>, <<>>>> /\ served = {} /\ fifo = TRUE

\* Combine pop, try_send and possible private restoration at the send.
Offer(d) ==
    LET ok == ~closed /\ Len(queue) < (IF Mode = "overflow" THEN 5 ELSE 4)
        lose == IF closed THEN Mode = "closed" ELSE Mode = "full"
        pop == IF ok THEN Mode # "copy" ELSE lose
    IN /\ Both /\ tried[d] < 4 /\ (refused[d] = 0 \/ Mode = "retry")
       /\ tried' = [tried EXCEPT ![d] = @ + 1]
       /\ refused' = IF ok \/ refused[d] # 0 THEN refused
                     ELSE [refused EXCEPT ![d] = tried[d]+1]
       /\ top' = [top EXCEPT ![d] = IF pop THEN @ - 1 ELSE @]
       /\ queue' = IF ok THEN Append(queue,top[d]) ELSE queue
       /\ UNCHANGED <<scenario, closed, held, served, fifo>>
Close == /\ Both /\ ~closed /\ closed' = TRUE
         /\ UNCHANGED <<scenario, top, tried, refused, queue, held, served, fifo>>

\* The comparison starts with four already offered. Helper 1 goes first
\* and its visit stalls forever. In the old case all four are a single
\* packet, represented flat here until its one receive.
Take(i) ==
    LET packet == scenario = "packet" \/ Mode = "hoard"
        back == Mode = "back"
        g == IF back THEN queue[Len(queue)] ELSE Head(queue)
    IN /\ held[i] = <<>> /\ queue # <<>>
       /\ Both \/ i = 1 \/ held[1] # <<>>
       /\ held' = [held EXCEPT ![i] = IF packet THEN queue ELSE <<g>>]
       /\ queue' = IF packet THEN <<>> ELSE IF back THEN SubSeq(queue,1,Len(queue)-1)
                   ELSE Tail(queue)
       /\ fifo' = (fifo /\ g = Head(queue))
       /\ UNCHANGED <<scenario, top, tried, refused, closed, served>>
Visit(i) ==
    /\ held[i] # <<>> /\ (Both \/ i = 2)
    /\ served' = served \cup {Head(held[i])}
    /\ held' = [held EXCEPT ![i] = Tail(@)]
    /\ UNCHANGED <<scenario, top, tried, refused, closed, queue, fifo>>
Next == Close \/ (\E i \in IDs: Offer(i) \/ Take(i) \/ Visit(i)) \/ UNCHANGED vars

Items(xs) == {xs[k] : k \in 1..Len(xs)}
Removed == (top[1]+1)..7 \cup (top[2]+1)..15
Goal ==
    /\ Len(queue) <= 4 /\ fifo
    /\ Removed = Items(queue) \cup Items(held[1]) \cup Items(held[2]) \cup served
    /\ Cardinality(Removed) = Len(queue)+Len(held[1])+Len(held[2])+Cardinality(served)
    /\ \A d \in IDs:
        /\ tried[d] = 8*d-1-top[d] + (IF refused[d] # 0 THEN 1 ELSE 0)
        /\ refused[d] = 0 \/ tried[d] = refused[d]
        /\ scenario # "packet" => Len(held[d]) <= 1
    /\ scenario = "single" /\ held[1] # <<>> =>
        /\ held[1] = <<7>>
        /\ Items(queue) \cup Items(held[2]) \cup served = {4,5,6}
    /\ scenario = "packet" => served = {} /\ held[2] = <<>>
    \* Check reachability separately. No eventual progress assumption.
    /\ (Mode = "others" => ~(scenario = "single" /\ served = {4,5,6}))
    /\ (Mode = "bound" => ~(scenario = "packet" /\ held[1] # <<>>))
    /\ (Mode = "drain" => ~(Both /\ Cardinality(served) = 8))
    /\ (Mode = "mixed" => ~(Both /\ queue = <<7,15,6,14>> /\ refused = <<3,0>>))
===========================================================================
