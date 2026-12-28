------------------------------ MODULE Fanout ------------------------------
EXTENDS Naturals, Sequences, FiniteSets
CONSTANT Mode
VARIABLES batch, path, boxes, closed, held, served, accepted, received
vars == <<batch, path, boxes, closed, held, served, accepted, received>>

\* One quick publication each from rooms 0 and 3. Room 0 has eight
\* ready jobs. Room 3 covers all five budgets, including the cap.
\* Each donor holds its first guest. A message contains only its room.
\* Room and target identify a hint only within this single publication.
Donors == {0, 3}
Workers == 0..3
Limit(d) == IF d = 0 THEN 1 ELSE IF batch >= 32 THEN 4 ELSE batch \div 8
Init == /\ batch \in {7, 8, 16, 24, 40}
        /\ path = [d \in Donors |-> <<>>] /\ closed = 0
        /\ boxes = [i \in Workers |-> <<>>]
        /\ held = Donors /\ served = {} /\ accepted = {} /\ received = {}

\* Linearize each try_send separately. A full or closed target rejects
\* only this attempt. Other donors and receivers can run between calls.
Offer(d) ==
    LET offset == Len(path[d])
        dest == IF Mode = "repeat" THEN d ELSE (d + offset) % 4
        ok == dest >= closed /\ (Len(boxes[dest]) = 0 \/ Mode = "overfill")
        room == IF Mode = "wrong" THEN 1 ELSE d
    IN /\ d \in held /\ offset < Limit(d)
       /\ path' = [path EXCEPT ![d] = Append(@, dest)]
       /\ boxes' = IF ok THEN [boxes EXCEPT ![dest] = Append(@, room)] ELSE boxes
       /\ accepted' = IF ok THEN accepted \cup {<<d, dest>>} ELSE accepted
       /\ held' = IF ok /\ Mode = "move" THEN held \ {d} ELSE held
       /\ UNCHANGED <<batch, closed, served, received>>

Tried(d) == {<<d, path[d][k]>>: k \in DOMAIN path[d]}
Refused(d) == Tried(d) \ accepted
Serve(d) ==
    /\ d \in held
    /\ Len(path[d]) = Limit(d) \/
       (Refused(d) # {} /\ (Mode = "break" \/ (Mode = "breakFull" /\ closed = 0)))
    /\ held' = held \ {d} /\ served' = served \cup {d}
    /\ UNCHANGED <<batch, path, boxes, closed, accepted, received>>

\* One consumer per inbox. A receive does not imply a successful pop.
\* No handler, stack, cancellation, retry, time or fairness assumption.
Receive(i) ==
    LET src == IF Mode = "steal" THEN (i + 1) % 4 ELSE i
    IN /\ Len(boxes[src]) > 0
       /\ received' = received \cup {<<Head(boxes[src]), i>>}
       /\ boxes' = IF Mode = "copy" THEN boxes ELSE [boxes EXCEPT ![src] = Tail(@)]
       /\ UNCHANGED <<batch, path, closed, held, served, accepted>>

Close == /\ closed < 4 /\ closed' = closed + 1
         /\ UNCHANGED <<batch, path, boxes, held, served, accepted, received>>
Next == Close \/ (\E d \in Donors: Offer(d) \/ Serve(d))
        \/ (\E i \in Workers: Receive(i)) \/ UNCHANGED vars

Depth == Len(boxes[0]) + Len(boxes[1]) + Len(boxes[2]) + Len(boxes[3])
Queued == UNION {{<<boxes[i][k], i>>: k \in DOMAIN boxes[i]}: i \in Workers}
Goal ==
    /\ held \cup served = Donors /\ held \cap served = {}
    /\ Depth <= 4 /\ (\A i \in Workers: Len(boxes[i]) <= 1)
    /\ accepted = Queued \cup received /\ Queued \cap received = {}
    /\ \A d \in Donors:
          /\ Len(path[d]) <= Limit(d) /\ Len(path[d]) = Cardinality(Tried(d))
          /\ \A k \in DOMAIN path[d]: path[d][k] = (d + k - 1) % 4
          /\ d \in served => Len(path[d]) = Limit(d)
    \* Reach a full channel set and both ways to skip 0 but still reach 1.
    /\ (Mode = "packed" => Depth < 4)
    /\ (Mode = "full" => ~(closed = 0 /\ <<3, 0>> \in Refused(3) /\ <<3, 1>> \in accepted))
    /\ (Mode = "closed" => ~(closed = 1 /\ <<0, 0>> \notin accepted /\
                          <<3, 0>> \in Refused(3) /\ <<3, 1>> \in accepted))
===========================================================================
