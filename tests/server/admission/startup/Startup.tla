------------------------------ MODULE Startup ------------------------------
EXTENDS Naturals, Sequences
CONSTANTS N, Mode, Fault
VARIABLES calls, replies, published, b, atB, atReturn, extra
vars == <<calls, replies, published, b, atB, atReturn, extra>>

\* #174, #233. Publish releases the complete pool (one worker in stop,
\* two otherwise). A takes the first slot, B can enter its handler before
\* A's. The slots control also has C queued. No disconnects,
\* address limits, new arrivals, or write failures. Once A has emitted
\* its last response its slot can be reused if socket drain also completes.
\* b = 0 queued, 1 accepted, 2 entered handler, 3 stopped while held, 4 replied.
\* N+1 marks a snapshot not yet taken. atB stays unset in stop mode.
Init == /\ calls = 0 /\ replies = <<>> /\ published = FALSE
        /\ b = 0 /\ atB = (N + 1) /\ atReturn = (N + 1) /\ extra = FALSE

\* A1 requests graceful stop while holding the only slot in stop mode.
\* In slots mode the driver stops after both callbacks and Return.
Stopped == (Mode = "stop" /\ calls = 1) \/ (Mode = "slots" /\ b >= 3)
Returned == atReturn # (N + 1)
Held == Mode \in {"held", "slots", "stop"}

CallA ==
    /\ published /\ calls = Len(replies) /\ calls < N /\ ~Stopped
    /\ calls' = calls + 1
    /\ UNCHANGED <<replies, published, b, atB, atReturn, extra>>

ReplyA ==
    /\ calls > Len(replies)
    /\ Mode = "held" => (Returned /\ b = 4)
    /\ Mode = "slots" => Stopped
    /\ Mode = "stop" => Returned
    /\ replies' = Append(replies, IF Fault = "wrongReply" THEN calls + 1 ELSE calls)
    /\ UNCHANGED <<calls, published, b, atB, atReturn, extra>>

\* Slot initialization and failures are separate in shutdown/slot_start.
\* A successful launch permits accept attempts and listener return in
\* either order. Publication alone does not mean a peer has been served.
Publish ==
    /\ ~published
    /\ published' = TRUE
    /\ UNCHANGED <<calls, replies, b, atB, atReturn, extra>>

Return ==
    /\ published /\ ~Returned /\ atReturn' = calls
    /\ UNCHANGED <<calls, replies, published, b, atB, extra>>

AcceptB ==
    /\ published \/ Fault = "early"
    /\ Mode \in {"stop", "drain"} => Len(replies) = N
    /\ b = 0 /\ (~Stopped \/ Fault = "ignoreStop")
    /\ b' = 1
    /\ UNCHANGED <<calls, replies, published, atB, atReturn, extra>>

CallB ==
    /\ b = 1 /\ b' = 2 /\ atB' = calls
    /\ UNCHANGED <<calls, replies, published, atReturn, extra>>

Stop ==
    /\ Mode = "slots" /\ calls = 1 /\ b = 2 /\ Returned /\ b' = 3
    /\ UNCHANGED <<calls, replies, published, atB, atReturn, extra>>

ReplyB ==
    /\ Mode = "held" => calls = 1
    /\ b = (IF Mode = "slots" THEN 3 ELSE 2) /\ b' = 4
    /\ UNCHANGED <<calls, replies, published, atB, atReturn, extra>>

Active == (IF published /\ Len(replies) < N THEN 1 ELSE 0) + (IF b \in {1,2,3} THEN 1 ELSE 0)
Capacity == IF Mode = "stop" THEN 1 ELSE 2
MaxSlots == IF Fault = "thirdSlot" THEN 3 ELSE Capacity
\* The third prequeued peer cannot be taken while both slots are held,
\* or after stop. The fault injects an additional accept while both are busy.
AcceptC ==
    /\ Mode = "slots" /\ calls = 1 /\ ~extra /\ b = 2 /\ ~Stopped
    /\ Active < MaxSlots
    /\ extra' = TRUE
    /\ UNCHANGED <<calls, replies, published, b, atB, atReturn>>

Worker == CallA \/ ReplyA \/ Publish \/ Return \/ AcceptB \/ CallB \/ ReplyB \/ AcceptC \/ Stop
Done == Returned /\ Len(replies) = N /\ (IF Mode = "stop" THEN b = 0 ELSE b = 4)
Next == Worker \/ (Done /\ UNCHANGED vars)
\* Every real step advances a finite history. Weak fairness of the
\* combined worker therefore suffices. A permanent stall is excluded.
Spec == Init /\ [][Next]_vars /\ WF_vars(Worker)
Unfair == Init /\ [][Next]_vars

Ordered == /\ Len(replies) <= calls /\ calls <= Len(replies) + 1 /\ calls <= N
           /\ \A i \in 1..Len(replies) : replies[i] = i
Ready == (calls > 0 \/ b > 0) => published
Admission == Active + (IF extra THEN 1 ELSE 0) <= Capacity
Backlog == /\ Mode = "stop" => b = 0
           /\ Mode = "slots" => ~extra
Prefix == /\ (b >= 2 => atB \in 0..calls)
          /\ (Returned => atReturn \in 0..calls)
          /\ (Mode = "drain" /\ b >= 2 => atB = N)
          /\ (Held => ((b >= 2 => atB <= 1) /\ (Returned => atReturn <= 1)))
Progress == <>Done
\* Deliberately stronger than the local contract.
OneTurn == b >= 2 => atB <= 1
=============================================================================
