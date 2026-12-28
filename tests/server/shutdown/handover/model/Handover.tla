---------------------------- MODULE Handover ----------------------------
EXTENDS Naturals
CONSTANT Scenario
VARIABLES phase, left, repeated, woke, stopIssued, peer

timer == <<phase, left, repeated, woke, stopIssued>>
vars == <<timer, peer>>
Init == /\ phase = "serving" /\ left = 0 /\ repeated = FALSE
        /\ woke = FALSE /\ stopIssued = FALSE
        /\ peer = <<"partial", "queued">>
Open == phase \in {"serving", "preparing"}
Done == /\ ~Open
        /\ \A i \in 1..2 : peer[i] \in {"replyA", "replyB", "closed"}

Enter(p, explicit) == /\ phase' = p /\ left' = 2 /\ repeated' = FALSE
                      /\ woke' = FALSE /\ stopIssued' = explicit
                      /\ UNCHANGED peer
Prepare == phase = "serving" /\ Enter("preparing", FALSE)
Stop == Scenario # "timerOnly" /\ Open /\ Enter("draining", TRUE)
Armed == phase \in {"preparing", "draining"} /\ ~Done
Tick == /\ Armed /\ left > 0 /\ left' = left - 1 /\ woke' = FALSE
        /\ UNCHANGED <<phase, repeated, stopIssued, peer>>
\* Allow one early callback per tick. Rearm against the original deadline.
Deliver == /\ Armed /\ ~woke
           /\ IF left = 0 \/ (Scenario = "earlyPrepare" /\ phase = "preparing")
                           \/ (Scenario = "earlyGrace" /\ phase = "draining")
              THEN IF phase = "preparing" THEN Enter("draining", FALSE)
                   ELSE phase' = "expired" /\ UNCHANGED <<left, repeated, woke, stopIssued, peer>>
              ELSE woke' = TRUE /\ UNCHANGED <<phase, left, repeated, stopIssued, peer>>
Repeat == /\ Armed /\ ~repeated /\ repeated' = TRUE
          /\ left' = IF Scenario = phase THEN 2 ELSE left
          /\ UNCHANGED <<phase, woke, stopIssued, peer>>

Move(i, status) == /\ peer' = [peer EXCEPT ![i] = status]
                   /\ UNCHANGED timer
\* A pending accept may already have removed peer 2 from the queue.
\* Its completion can reach the worker after accepts have been cancelled.
TakeA == peer[2] = "queued" /\ (phase = "serving" \/ (phase = "preparing" /\ Scenario = "steal")) /\ Move(2, "racing")
Settle == peer[2] = "racing" /\ Move(2, "sent")
TakeB == phase # "serving" /\ peer[2] = "queued" /\ Move(2, "B")
ReplyB == peer[2] = "B" /\ Move(2, "replyB")

\* The test holds the last byte until preparation or direct stop.
Send == phase # "serving" /\ peer[1] = "partial" /\ Move(1, "sent")
Admit(i) == peer[i] = "sent" /\ (Open \/ Scenario = "late") /\ Move(i, "active")
Retire(i) == ~Open /\ peer[i] \in {"partial", "sent"} /\ Move(i, "closed")
Finish(i) == /\ peer[i] = "active"
             /\ Move(i, IF phase = "expired" \/ (phase = "draining" /\ Scenario = "abort")
                         THEN "closed" ELSE "replyA")

Work == Prepare \/ Stop \/ Tick \/ Deliver \/ Repeat \/ TakeA \/ Settle \/ TakeB \/ ReplyB
        \/ Send \/ (\E i \in 1..2 : Admit(i) \/ Retire(i) \/ Finish(i))
Next == Work \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)

Progress == <>Done
Queue == (phase # "serving" /\ peer[2] = "queued") ~> (peer[2] = "replyB")
NoRenewal == [][phase = phase' => left' <= left]_vars
DrainStart == [][(Open /\ phase' = "draining") =>
                 (stopIssued' \/ (phase = "preparing" /\ left = 0))]_vars
Expiry == [][(phase = "draining" /\ phase' = "expired") => left = 0]_vars
Admission == [][(\E i \in 1..2 : peer[i] # "active" /\ peer'[i] = "active") => Open]_vars
Grace == [][(\E i \in 1..2 : peer[i] = "active" /\ peer'[i] = "closed") => phase = "expired"]_vars

\* Negated witnesses. TLC must find both histories without a fault.
NoOverlap == ~(phase = "preparing" /\ peer = <<"replyA", "replyB">>)
SendGuaranteesReply == (phase = "preparing" /\ peer[1] = "sent") ~> (peer[1] = "replyA" \/ phase = "expired")
=============================================================================
