------------------------------ MODULE Startup ------------------------------
EXTENDS Naturals, Sequences
CONSTANTS N, Mode, Fault
VARIABLES calls, replies, second, b, atB, atReturn, extra
vars == <<calls, replies, second, b, atB, atReturn, extra>>

\* #174. Two slots on a borrowed listener. A has been taken by slot one.
\* B is queued, and the slots control also has C queued. No disconnects,
\* address limits, new arrivals, or write failures. Once A has emitted
\* its last response its slot can be reused if socket drain also completes.
\* b = 0 queued, 1 accepted, 2 entered handler, 3 stopped while held, 4 replied.
\* N+1 marks a snapshot not yet taken. atB stays unset in stop mode.
Init == /\ calls = 0 /\ replies = <<>> /\ second = FALSE
        /\ b = 0 /\ atB = (N + 1) /\ atReturn = (N + 1) /\ extra = FALSE

\* A1 requests graceful stop in stop mode, before starting slot two.
\* In slots mode the driver stops after both callbacks and Return.
Stopped == (Mode = "stop" /\ calls = 1) \/ (Mode = "slots" /\ b >= 3)
Returned == atReturn # (N + 1)
Held == Mode \in {"held", "slots", "stop"}

CallA ==
    /\ calls = Len(replies) /\ calls < N /\ ~Stopped
    /\ calls' = calls + 1
    /\ UNCHANGED <<replies, second, b, atB, atReturn, extra>>

ReplyA ==
    /\ calls > Len(replies)
    /\ Mode = "held" => (Returned /\ b = 4)
    /\ Mode = "slots" => Stopped
    /\ Mode = "stop" => Returned
    /\ replies' = Append(replies, IF Fault = "wrongReply" THEN calls + 1 ELSE calls)
    /\ UNCHANGED <<calls, second, b, atB, atReturn, extra>>

\* RunSlots calls ConnectionSlot(i) directly. A completely synchronous
\* pipeline can run to the closing drain before slot two starts.
\* Partial allows an earlier suspension at any point. Held schedules
\* start the second slot when A1 returns its incomplete task.
Launch ==
    /\ ~second
    /\ Mode = "partial" \/ (Held /\ calls = 1) \/ Len(replies) = N
    /\ second' = TRUE
    /\ UNCHANGED <<calls, replies, b, atB, atReturn, extra>>

Return ==
    /\ second /\ ~Returned /\ atReturn' = calls
    /\ UNCHANGED <<calls, replies, second, b, atB, extra>>

AcceptB ==
    /\ (second \/ Len(replies) = N) /\ b = 0 /\ (~Stopped \/ Fault = "ignoreStop")
    /\ b' = 1
    /\ UNCHANGED <<calls, replies, second, atB, atReturn, extra>>

CallB ==
    /\ b = 1 /\ b' = 2 /\ atB' = calls
    /\ UNCHANGED <<calls, replies, second, atReturn, extra>>

Stop ==
    /\ Mode = "slots" /\ b = 2 /\ Returned /\ b' = 3
    /\ UNCHANGED <<calls, replies, second, atB, atReturn, extra>>

ReplyB ==
    /\ b = (IF Mode = "slots" THEN 3 ELSE 2) /\ b' = 4
    /\ UNCHANGED <<calls, replies, second, atB, atReturn, extra>>

Active == (IF Len(replies) < N THEN 1 ELSE 0) + (IF b \in {1,2,3} THEN 1 ELSE 0)
MaxSlots == IF Fault = "thirdSlot" THEN 3 ELSE 2
\* The third prequeued peer cannot be taken while both slots are held,
\* or after stop. The fault injects an additional accept while both are busy.
AcceptC ==
    /\ Mode = "slots" /\ ~extra /\ b = 2 /\ ~Stopped
    /\ Active < MaxSlots
    /\ extra' = TRUE
    /\ UNCHANGED <<calls, replies, second, b, atB, atReturn>>

Worker == CallA \/ ReplyA \/ Launch \/ Return \/ AcceptB \/ CallB \/ ReplyB \/ AcceptC \/ Stop
Done == Returned /\ Len(replies) = N /\ (IF Mode = "stop" THEN b = 0 ELSE b = 4)
Next == Worker \/ (Done /\ UNCHANGED vars)
\* Every real step advances a finite history. Weak fairness of the
\* combined worker therefore suffices. A permanent stall is excluded.
Spec == Init /\ [][Next]_vars /\ WF_vars(Worker)
Unfair == Init /\ [][Next]_vars

Ordered == /\ Len(replies) <= calls /\ calls <= Len(replies) + 1 /\ calls <= N
           /\ \A i \in 1..Len(replies) : replies[i] = i
Admission == Active + (IF extra THEN 1 ELSE 0) <= 2
Backlog == /\ Mode = "stop" => b = 0
           /\ Mode = "slots" => ~extra
Prefix == /\ (b >= 2 => atB \in 0..calls)
          /\ (Returned => atReturn \in 0..calls)
          /\ (Mode = "inline" => ((b >= 2 => atB = N) /\ (Returned => atReturn = N)))
          /\ (Held => ((b >= 2 => atB = 1) /\ (Returned => atReturn = 1)))
Progress == <>Done
\* Deliberately stronger than the local contract.
OneTurn == b >= 2 => atB <= 1
=============================================================================
