--------------------------- MODULE RelayRoute ---------------------------
EXTENDS Naturals, Sequences, FiniteSets
CONSTANT Mode
VARIABLES donors, boxes, work, path, closed, refusal, popped, served
vars == <<donors, boxes, work, path, closed, refusal, popped, served>>

\* One publication per room. Room 3 has budget four, the others one.
\* Model a successful first pop per receive and enough remaining work
\* for the maximum continuation. Relay checks stack ownership, stale
\* and empty pulls and subsequent pops. Here "serve" releases a worker
\* after its visit loop. No assumption that a worker will make progress.
Workers == 0..3
Init == /\ donors = Workers /\ boxes = [i \in Workers |-> <<>>]
        /\ work = [i \in Workers |-> 0] /\ path = <<>>
        /\ closed = 0 /\ refusal = "none"
        /\ popped = 0 /\ served = 0

\* A send linearizes without waiting. Refusal changes no inbox.
Free(i) == Len(boxes[i]) = 0 \/ Mode = "overfill"
Send(i, room, budget) ==
    boxes' = IF i < closed \/ ~Free(i) THEN boxes
             ELSE [boxes EXCEPT ![i] = Append(@, <<room, budget>>)]

Publish(i) ==
    /\ i \in donors /\ donors' = donors \ {i}
    /\ Send(i, i, IF i = 3 THEN 4 ELSE 1)
    /\ UNCHANGED <<work, path, closed, refusal, popped, served>>

\* Receiving empties an inbox before service. That worker can already
\* have a new message waiting while still busy with its previous one.
Take(i) ==
    LET src == IF Mode = "steal" THEN (i + 1) % 4 ELSE i
        msg == Head(boxes[src])
    IN /\ work[i] = 0 /\ Len(boxes[src]) > 0
       /\ boxes' = [boxes EXCEPT ![src] = Tail(@)]
       /\ work' = [work EXCEPT ![i] = msg[2]]
       /\ path' = IF msg[1] = 3 THEN Append(path, i) ELSE path
       /\ popped' = popped + 1
       /\ UNCHANGED <<donors, closed, refusal, served>>

Target(i) == IF Mode = "self" THEN i
             ELSE IF Mode = "wrap" /\ i = 3 THEN 1
             ELSE (i + 1) % 4

\* Only room 3 can have budget above one. Forward once before service.
\* Budget one in work means the worker can now serve, even on refusal.
Relay(i) ==
    LET dest == Target(i)
        reason == IF dest < closed THEN "closed" ELSE IF Free(dest) THEN "none" ELSE "full"
    IN /\ work[i] > 1
       /\ Send(dest, IF Mode = "wrong" THEN dest ELSE 3, work[i] - 1)
       /\ refusal' = reason
       /\ work' = [work EXCEPT ![i] = IF Mode = "lose" /\ reason # "none" THEN 0 ELSE 1]
       /\ UNCHANGED <<donors, path, closed, popped, served>>

Serve(i) ==
    /\ work[i] = 1 /\ work' = [work EXCEPT ![i] = 0]
    /\ served' = served + 1
    /\ UNCHANGED <<donors, boxes, path, closed, refusal, popped>>

\* close(box0) through close(box3) in order. Already queued messages
\* may drain. Cancellation, joins and shutdown completion are out of scope.
Close == /\ closed < 4 /\ closed' = closed + 1
         /\ UNCHANGED <<donors, boxes, work, path, refusal, popped, served>>
Next == Close \/ (\E i \in Workers: Publish(i) \/ Take(i) \/ Relay(i) \/ Serve(i))
        \/ UNCHANGED vars

Depth == Len(boxes[0]) + Len(boxes[1]) + Len(boxes[2]) + Len(boxes[3])
Correct(i, msg) ==
    IF msg[1] = 3 THEN i = (3 + 4 - msg[2]) % 4 ELSE msg = <<i, 1>>
Goal ==
    /\ Depth <= 4
    /\ \A i \in Workers: Len(boxes[i]) <= 1 /\ \A k \in DOMAIN boxes[i]: Correct(i, boxes[i][k])
    /\ Len(path) = Cardinality({path[k]: k \in DOMAIN path})
    /\ \A k \in DOMAIN path: path[k] = (3 + k - 1) % 4
    /\ popped = served + Cardinality({i \in Workers: work[i] > 0})
    \* Reachability controls. A single busy inbox can refuse a hint
    \* even with three slots free elsewhere.
    /\ (Mode = "all" => Len(path) < 4)
    /\ (Mode = "packed" => Depth < 4)
    /\ (Mode = "full" => ~(refusal = "full" /\ Depth = 1))
    /\ (Mode = "closed" => refusal # "closed")
===========================================================================
