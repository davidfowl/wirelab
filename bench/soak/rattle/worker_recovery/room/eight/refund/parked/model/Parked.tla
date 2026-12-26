----------------------------- MODULE Parked -----------------------------
EXTENDS Naturals
CONSTANTS First, Fault
Bodies == 1..2
Charge == <<65536, 4194304>>
Capacity == Charge[1] + Charge[2]
VARIABLES phase, free, grants, refunds, probe
vars == <<phase, free, grants, refunds, probe>>

Init == /\ phase = <<"new","new">> /\ free = Capacity
        /\ grants = <<0,0>> /\ refunds = <<0,0>> /\ probe = 0

Busy(i) == phase[i] \in {"reserved","collect","resumed","last"}
Idle == \A i \in Bodies : ~Busy(i)
Move(i, state) == phase' = [phase EXCEPT ![i] = state]

Take(i) ==
    /\ Idle /\ phase[i] = "new" /\ free >= Charge[i]
    /\ free' = free - Charge[i] /\ Move(i, "reserved")
    /\ UNCHANGED <<grants, refunds, probe>>

Continue(i) ==
    /\ phase[i] = "reserved" /\ Move(i, "collect")
    /\ grants' = [grants EXCEPT ![i] = @ + 1]
    /\ UNCHANGED <<free, refunds, probe>>

\* Slot::keep_upload and Reservation::keep. Permit one more incomplete visit.
Park(i) ==
    /\ phase[i] \in {"collect","resumed"}
    /\ Move(i, IF phase[i] = "collect" THEN "parked" ELSE "again")
    /\ free' = IF Fault = "park" THEN free + Charge[i] ELSE free
    /\ UNCHANGED <<grants, refunds, probe>>

\* A third, one-byte fixed Expect request tests admission before either tail.
Probe ==
    /\ phase = <<"parked","parked">> /\ probe = 0
    /\ probe' = IF free >= 1 THEN 100 ELSE 503
    /\ UNCHANGED <<phase, free, grants, refunds>>

CanFinish(i) == i = First \/ phase[First] = "done"
Resume(i) ==
    /\ Idle /\ probe # 0 /\ phase[i] \in {"parked","again"}
    /\ phase[i] = "parked" \/ CanFinish(i)
    /\ IF Fault = "debit" /\ free < Charge[i]
       THEN /\ Move(i, "refused") /\ UNCHANGED <<free, grants>>
       ELSE /\ Move(i, IF phase[i] = "parked" THEN "resumed" ELSE "last")
            /\ free' = IF Fault = "debit" THEN free - Charge[i] ELSE free
            /\ grants' = IF Fault = "repeat" THEN [grants EXCEPT ![i] = @ + 1] ELSE grants
    /\ UNCHANGED <<refunds, probe>>

Finish(i) ==
    /\ CanFinish(i) /\ phase[i] \in {"resumed","last"} /\ Move(i, "done")
    /\ LET n == CASE Fault = "omit" -> 0 [] Fault = "twice" -> 2 [] OTHER -> 1
       IN /\ free' = free + n * Charge[i]
          /\ refunds' = [refunds EXCEPT ![i] = @ + n]
    /\ UNCHANGED <<grants, probe>>

Step == Probe \/ \E i \in Bodies : Take(i) \/ Continue(i) \/ Park(i) \/ Resume(i) \/ Finish(i)
Done == phase = <<"done","done">>
Next == Step \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Step)
Progress == <>Done

Held(i) == IF phase[i] \in {"new","done"} THEN 0 ELSE Charge[i]
Ledger == free + Held(1) + Held(2) = Capacity
OneWorker == ~(Busy(1) /\ Busy(2))
Refusal == probe \in {0,503}
Admitted == \A i \in Bodies : phase[i] # "refused"
Once == \A i \in Bodies :
    /\ grants[i] = (IF phase[i] \in {"new","reserved"} THEN 0 ELSE 1)
    /\ refunds[i] = (IF phase[i] = "done" THEN 1 ELSE 0)
=========================================================================
