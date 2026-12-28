------------------------------ MODULE Relay ------------------------------
EXTENDS Naturals, FiniteSets
CONSTANT Mode
VARIABLES left, fresh, retired, held, phase, turns, snapshot, queued,
          sent, part, invalid
vars == <<left, fresh, retired, held, phase, turns, snapshot, queued,
          sent, part, invalid>>

\* Follow one lineage in room 3. A quick poll of 16, one local pop,
\* publication, then one successful send. Two helpers suffice for its
\* budget of two. Other rooms and senders affect only try_send success.
\* Each take linearizes under the aside mutex. Sending and service are
\* separate steps after release. No fairness, shutdown or time.
Helpers == 1..2
Init == /\ left = 15 /\ fresh = FALSE /\ retired = {}
        /\ held = <<0, 0>> /\ phase = <<"next", "next">>
        /\ turns = <<0, 0>> /\ snapshot = <<0, 0>>
        /\ queued = 2 /\ sent = 1 /\ part = 3 /\ invalid = FALSE

Base == IF fresh THEN 15 ELSE 0
Stack == (Base + 1)..(Base + left)
Budget(a) == 3 - a

\* A helper may be delayed before taking the mutex. Empty and absent
\* watches both return no job. Record only the post-pop length.
Take(a) ==
    /\ phase[a] = "next"
    /\ turns[a] > 0 \/ (queued = Budget(a) /\ sent = a)
    /\ queued' = IF turns[a] = 0 THEN 0 ELSE queued
    /\ turns' = [turns EXCEPT ![a] = @ + 1]
    /\ held' = [held EXCEPT ![a] = IF left = 0 THEN 0 ELSE Base + left]
    /\ left' = IF left = 0 \/ Mode = "copy" THEN left ELSE left - 1
    /\ snapshot' = [snapshot EXCEPT ![a] = left']
    /\ phase' = [phase EXCEPT ![a] = "offer"]
    /\ UNCHANGED <<fresh, retired, sent, part, invalid>>

Child(a) ==
    IF held[a] = 0 THEN (IF Mode = "empty" THEN 1 ELSE 0)
    ELSE IF turns[a] # 1 /\ Mode # "repeat" THEN 0
    ELSE IF Mode = "reset" /\ fresh THEN snapshot[a] \div 8
    ELSE IF Budget(a) > 1 /\ snapshot[a] >= 8 THEN 1 ELSE 0

\* A closed or full four-place channel can reject the offer. It never
\* owns a guest. Only a successful offer changes this lineage's queue.
Offer(a, accept) ==
    LET attempt == Child(a) > 0
        send == attempt /\ accept
    IN /\ phase[a] = "offer"
       /\ invalid' = (attempt /\ (held[a] = 0 \/ turns[a] # 1))
       /\ queued' = IF send THEN Child(a) ELSE queued
       /\ sent' = IF send THEN sent + 1 ELSE sent
       /\ part' = IF send /\ Mode = "wrong" THEN 0 ELSE part
       /\ held' = IF attempt /\ ~accept /\ Mode = "lose"
                  THEN [held EXCEPT ![a] = 0] ELSE held
       /\ phase' = [phase EXCEPT ![a] = IF held[a] = 0 THEN "stop" ELSE "visit"]
       /\ snapshot' = [snapshot EXCEPT ![a] = 0]
       /\ UNCHANGED <<left, fresh, retired, turns>>

Visit(a) ==
    /\ phase[a] = "visit"
    /\ retired' = retired \cup {held[a]}
    /\ held' = [held EXCEPT ![a] = 0]
    /\ phase' = [phase EXCEPT ![a] = IF turns[a] = 8 THEN "stop" ELSE "next"]
    /\ UNCHANGED <<left, fresh, turns, snapshot, queued, sent, part, invalid>>

\* The owner can reclaim the old stack, then publish a larger batch.
\* Retired jobs leave this model, even if still locally in service.
Retake ==
    /\ left > 0 /\ left' = 0 /\ retired' = retired \cup Stack
    /\ UNCHANGED <<fresh, held, phase, turns, snapshot, queued, sent, part, invalid>>

Publish ==
    /\ left = 0 /\ ~fresh /\ fresh' = TRUE /\ left' = 31
    /\ UNCHANGED <<retired, held, phase, turns, snapshot, queued, sent, part, invalid>>

Next == (\E a \in Helpers: Take(a) \/ Visit(a) \/ (\E ok \in BOOLEAN: Offer(a, ok)))
        \/ Retake \/ Publish \/ UNCHANGED vars

Active == {a \in Helpers: held[a] # 0}
Jobs == 1..(IF fresh THEN 46 ELSE 15)
Goal ==
    /\ Stack \cup retired \cup {held[a]: a \in Active} = Jobs
    /\ Cardinality(retired) + Cardinality(Active) + left = Cardinality(Jobs)
    /\ sent <= 2 /\ sent + queued <= 3 /\ part = 3 /\ ~invalid
    /\ \A a \in Helpers: turns[a] <= 8
    \* Witness a successor that reaches a new batch before its sender visits.
    /\ (Mode = "witness" => ~(held[1] = 15 /\ held[2] = 46))
===========================================================================
