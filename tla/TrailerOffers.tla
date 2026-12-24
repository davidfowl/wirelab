-------------------------- MODULE TrailerOffers --------------------------
EXTENDS Naturals, Sequences
CONSTANT Fault

\* Two GETs on one persistent connection. Request 1 selects abc and
\* request 2 selects empty content. Each would have one optional note.
VARIABLES client, capable, policy, sent, offers, replies, relayed, seen
params == <<client, capable, policy>>
vars == <<params, sent, offers, replies, relayed, seen>>
Pairs == [1..2 -> BOOLEAN]
Init == /\ client \in Pairs /\ capable \in Pairs
        /\ policy \in {"always", "never", "offered"}
        /\ sent = 0 /\ offers = <<>> /\ replies = <<>> /\ relayed = <<>> /\ seen = <<>>

Send == /\ sent < 2 /\ sent' = sent + 1
        /\ UNCHANGED <<params, offers, replies, relayed, seen>>
\* The relay strips the incoming TE and makes its own promise to the origin.
Request == LET i == Len(offers) + 1 IN
           /\ i <= sent
           /\ offers' = Append(offers, client[i] /\ (capable[i] \/ Fault = "copy"))
           /\ UNCHANGED <<params, sent, replies, relayed, seen>>
Reply == LET i == Len(replies) + 1 IN
         /\ i <= Len(offers)
         /\ LET offer == offers[IF Fault = "sticky" THEN 1 ELSE i] IN
            replies' = Append(replies, [id |-> i, note |-> CASE policy = "never" -> FALSE
                                                           [] policy = "always" -> TRUE
                                                           [] OTHER -> offer])
         /\ UNCHANGED <<params, sent, offers, relayed, seen>>
Relay == LET i == Len(relayed) + 1 IN
         /\ i <= Len(replies)
         /\ ~(Fault = "stall" /\ i = 2 /\ offers[1] /\ ~offers[2])
         /\ relayed' = Append(relayed, [replies[i] EXCEPT !.note = @ /\ capable[i] /\ client[i]])
         /\ UNCHANGED <<params, sent, offers, replies, seen>>
Receive == /\ Len(seen) < Len(relayed)
           /\ seen' = Append(seen, relayed[Len(seen) + 1])
           /\ UNCHANGED <<params, sent, offers, replies, relayed>>
Finished == Len(seen) = 2
Work == Send \/ Request \/ Reply \/ Relay \/ Receive
Next == Work \/ (Finished /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)
Completion == <>Finished

Ordered == /\ Len(seen) <= Len(relayed) /\ Len(relayed) <= Len(replies)
           /\ Len(replies) <= Len(offers) /\ Len(offers) <= sent /\ sent <= 2
           /\ \A i \in DOMAIN seen : seen[i].id = i
Promised == \A i \in DOMAIN offers : offers[i] = (client[i] /\ capable[i])
PerRequest == \A i \in DOMAIN replies :
    replies[i].note = (policy = "always" \/ (policy = "offered" /\ offers[i]))
Delivery == \A i \in DOMAIN seen :
    /\ seen[i].note => replies[i].note /\ client[i] /\ capable[i]
    /\ offers[i] => seen[i].note = replies[i].note
=============================================================================
