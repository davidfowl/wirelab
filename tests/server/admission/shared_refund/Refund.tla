----------------------------- MODULE Refund -----------------------------
EXTENDS Naturals

CONSTANTS Fault, Focused
Pairs == IF Focused THEN {<<2,2>>} ELSE {<<1,3>>, <<2,2>>, <<3,0>>}
Sizes == IF Focused THEN {2} ELSE 1..4
VARIABLES pair, size, app, lease, survivor, refunds, free, probe, justified
vars == <<pair, size, app, lease, survivor, refunds, free, probe, justified>>

\* Just after host A cancels a buffered producer. One pending callback
\* can retain its request. One write can retain the transport buffer.
\* Host B shares A's counter and survives cancellation of A.
Capacity == 4
Cost == pair[1]
Other == IF survivor THEN pair[2] ELSE 0
Init == /\ pair \in Pairs /\ size \in Sizes
        /\ app = TRUE /\ lease = TRUE /\ survivor = (pair[2] # 0)
        /\ refunds = 0 /\ free = Capacity - Cost - Other
        /\ probe = "ready" /\ justified = TRUE

Settle ==
    /\ app /\ app' = FALSE
    /\ UNCHANGED <<pair, size, lease, survivor, refunds, free, probe, justified>>
Drain ==
    /\ lease /\ lease' = FALSE
    /\ UNCHANGED <<pair, size, app, survivor, refunds, free, probe, justified>>

\* A completed callback may still await observation by its continuation.
\* Returning the old charge is a separate step after the two owners finish.
RefundDue == CASE Fault = "taskOnly" -> ~app
               [] Fault = "writeOnly" -> ~lease
               [] OTHER -> ~app /\ ~lease
Credit ==
    /\ refunds = 0 /\ RefundDue
    /\ refunds' = CASE Fault = "double" -> 2 [] Fault = "leak" -> 0 [] OTHER -> 1
    /\ free' = IF Fault = "reset" THEN Capacity ELSE free + Cost * refunds'
    /\ UNCHANGED <<pair, size, app, lease, survivor, probe, justified>>

FinishOther ==
    /\ survivor /\ survivor' = FALSE /\ free' = free + Other
    /\ UNCHANGED <<pair, size, app, lease, refunds, probe, justified>>

\* The independent oracle reconstructs outstanding ownership from events.
\* A due but unobserved refund still occupies the counter. An earlier
\* credit cannot erase a live callback or a live transport lease.
Outstanding == IF app \/ lease \/ refunds = 0 THEN Cost ELSE 0
Try ==
    /\ probe = "ready"
    /\ LET grant == size <= free
       IN /\ justified' = (grant = (Outstanding + Other + size <= Capacity))
          /\ probe' = IF grant THEN "held" ELSE "refused"
          /\ free' = IF grant THEN free - size ELSE free
    /\ UNCHANGED <<pair, size, app, lease, survivor, refunds>>
FinishProbe ==
    /\ probe = "held" /\ probe' = "returned" /\ free' = free + size
    /\ UNCHANGED <<pair, size, app, lease, survivor, refunds, justified>>

Done == ~app /\ ~lease /\ ~survivor /\ refunds > 0 /\ probe \in {"returned","refused"}
Step == Settle \/ Drain \/ Credit \/ FinishOther \/ Try \/ FinishProbe
Next == Step \/ (Done /\ UNCHANGED vars)
\* Each actor eventually takes a continuously enabled action. In particular
\* the ignored cancellation does not mean that the callback can run forever.
Spec == Init /\ [][Next]_vars /\ WF_vars(Settle) /\ WF_vars(Drain) /\ WF_vars(Credit)
        /\ WF_vars(FinishOther) /\ WF_vars(Try) /\ WF_vars(FinishProbe)

AfterBoth == refunds > 0 => ~app /\ ~lease
Once == refunds <= 1
Balance == free + Outstanding + Other + (IF probe = "held" THEN size ELSE 0) = Capacity
Admission == justified
Recovery == <>(Done /\ refunds = 1 /\ free = Capacity)
=========================================================================
