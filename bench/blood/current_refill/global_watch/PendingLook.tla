---------------------------- MODULE PendingLook ----------------------------
EXTENDS Integers, FiniteSets
CONSTANT Mode
VARIABLES stage, bit, free, ordinary, closed
vars == <<stage, bit, free, ordinary, closed>>

\* Two slow publishers saw positive free. The first set aside the
\* watch. A second worker can retake and republish even before send.
\* Three waiting workers registered, one ordinary job already debited
\* and queued. Capacity one forces Full. Ordinary owner drain models
\* an unrelated Look, Serve or Report without changing that protocol.
IDs == 1..2
Init == /\ stage = <<"ready","idle">> /\ bit = FALSE
        /\ free = 2 /\ ordinary = TRUE /\ closed = FALSE
Publish ==
    /\ stage[2] \in {"idle","held"}
    \* Force both retake and republication inside the reservation window.
    /\ Mode = "race" => stage[1] = "send"
    /\ stage' = [stage EXCEPT ![2] = IF @ = "idle" THEN "held" ELSE "ready"]
    /\ UNCHANGED <<bit, free, ordinary, closed>>
Ordinary ==
    /\ ordinary /\ ordinary' = FALSE /\ free' = free+1
    \* Force Full before opening space in the retry witness.
    /\ Mode = "again" => stage[1] = "full"
    /\ bit' = IF Mode = "foreign" THEN FALSE ELSE bit
    /\ UNCHANGED <<stage, closed>>
Close == /\ ~closed /\ closed' = TRUE
         /\ UNCHANGED <<stage, bit, free, ordinary>>

\* Atomic swap. Suppression must neither debit nor send.
Claim(i) ==
    /\ stage[i] = "ready"
    /\ stage' = [stage EXCEPT ![i] = IF bit /\ Mode # "double" THEN "skip" ELSE "claim"]
    /\ bit' = TRUE /\ free' = IF bit /\ Mode = "charge" THEN free-1 ELSE free
    /\ UNCHANGED <<ordinary, closed>>
Debit(i) ==
    /\ stage[i] = "claim" /\ stage' = [stage EXCEPT ![i] = "send"]
    /\ free' = free-1 /\ UNCHANGED <<bit, ordinary, closed>>
Try(i) ==
    LET outcome == IF closed THEN "closed" ELSE IF ordinary THEN "full" ELSE "queued"
    IN /\ stage[i] = "send" /\ stage' = [stage EXCEPT ![i] = outcome]
       /\ bit' = IF Mode = "early" THEN FALSE ELSE bit
       /\ UNCHANGED <<free, ordinary, closed>>
\* A queued hint can go to take_job (owner or teardown) or to an
\* already counted without_watch worker. The latter owes no refund.
Receive(i) ==
    /\ stage[i] = "queued" /\ \E path \in {"owner","waiter"}:
         stage' = [stage EXCEPT ![i] = path]
    /\ UNCHANGED <<bit, free, ordinary, closed>>
Refund(i) ==
    /\ stage[i] \in {"owner","full","closed"}
    /\ stage' = [stage EXCEPT ![i] = "refunded"]
    /\ free' = IF Mode = stage[i] THEN free ELSE free+1
    /\ UNCHANGED <<bit, ordinary, closed>>
Clear(i) ==
    /\ stage[i] \in {"refunded","waiter"}
    /\ stage' = [stage EXCEPT ![i] = IF @ = "waiter" THEN "woke" ELSE "done"]
    /\ free' = IF Mode = "extra" /\ stage[i] = "waiter" THEN free+1 ELSE free
    /\ bit' = FALSE /\ UNCHANGED <<ordinary, closed>>
\* Bad delayed cleanup by the first attempt clobbers the new reservation.
Late == /\ Mode = "late" /\ stage[1] = "done" /\ stage[2] = "queued"
        /\ bit' = FALSE /\ UNCHANGED <<stage, free, ordinary, closed>>
Next == Publish \/ Ordinary \/ Close \/ Late \/ UNCHANGED vars
        \/ (\E i \in IDs: Claim(i) \/ Debit(i) \/ Try(i) \/ Receive(i) \/ Refund(i) \/ Clear(i))

Outstanding == {i \in IDs: stage[i] \in
    {"claim","send","queued","full","closed","owner","waiter","refunded"}}
Debited == {i \in IDs: stage[i] \in
    {"send","queued","full","closed","owner","waiter","woke"}}
Goal ==
    /\ Cardinality(Outstanding) = (IF bit THEN 1 ELSE 0)
    /\ free + Cardinality(Debited) + (IF ordinary THEN 1 ELSE 0) = 3
    \* Witness overlap before send, both consumers, full then successful
    \* retry by a new publisher, and cancellation on a closed channel.
    /\ Mode = "race" => stage # <<"send","skip">>
    /\ Mode = "drain" => stage # <<"owner","skip">>
    /\ Mode = "wake" => stage # <<"woke","queued">>
    /\ Mode = "failure" => stage # <<"full","skip">>
    /\ Mode = "shutdown" => stage # <<"closed","skip">>
    /\ Mode = "again" => stage # <<"done","queued">>
=============================================================================
