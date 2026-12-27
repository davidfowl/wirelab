---------------------------- MODULE Churn ----------------------------
EXTENDS Naturals
CONSTANT Double
VARIABLES A, D, offered, accepted, left, retired, extra
vars == <<A,D,offered,accepted,left,retired,extra>>
Slots == 4
Used == Slots - left - retired + accepted + extra
Settled == accepted = A /\ left = D
Done == Settled /\ Used = Slots
Init ==
  /\ A \in 0..2 /\ D \in 0..A
  /\ offered = 0 /\ accepted = 0 /\ left = 0 /\ retired = 0 /\ extra = 0

Offer == /\ offered < A /\ offered' = offered + 1
         /\ UNCHANGED <<A,D,accepted,left,retired,extra>>
Leave == /\ left < D /\ left' = left + 1
         /\ UNCHANGED <<A,D,offered,accepted,retired,extra>>
Retire ==
  /\ accepted < offered /\ retired < Slots - D
  /\ Used = Slots \/ (Double /\ retired = accepted + 1)
  /\ retired' = retired + 1
  /\ UNCHANGED <<A,D,offered,accepted,left,extra>>
Admit == /\ accepted < offered /\ Used < Slots /\ accepted' = accepted + 1
         /\ UNCHANGED <<A,D,offered,left,retired,extra>>
Restore == /\ Settled /\ Used < Slots /\ extra' = extra + 1
           /\ UNCHANGED <<A,D,offered,accepted,left,retired>>

Watch == Retire \/ Admit \/ Restore
Next == Offer \/ Leave \/ Watch \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Offer) /\ WF_vars(Leave) /\ WF_vars(Watch)
Progress == <>Done
Bound == retired <= accepted + 1 /\ retired <= A
Balance == Done => (retired >= A - D /\ retired = A - D + extra)
Capacity == Used \in 0..Slots
======================================================================
