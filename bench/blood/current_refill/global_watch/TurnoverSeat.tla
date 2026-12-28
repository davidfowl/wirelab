--------------------------- MODULE TurnoverSeat ---------------------------
EXTENDS Naturals, Sequences, FiniteSets
CONSTANT Mode
VARIABLES attempts, closing, freed, seated, previous, verified
vars == <<attempts, closing, freed, seated, previous, verified>>

\* Two watches each have place zero. Their original occupants have
\* different acceptance stamps. One waiter, no other replacement.
\* Each incumbent may independently send, begin closing after an
\* announced reply and release its seat. Close return isn't a prerequisite.
Seats == {1,2}
Old(i) == <<i,0,10+i>>
Members(xs) == {xs[k] : k \in 1..Len(xs)}
Init == /\ attempts = <<>> /\ closing = <<>> /\ freed = <<>>
        /\ seated = {} /\ previous = <<>> /\ verified = 0

Attempt(i) ==
    /\ i \notin Members(attempts) /\ attempts' = Append(attempts,i)
    /\ UNCHANGED <<closing, freed, seated, previous, verified>>
Close(i) ==
    /\ i \in Members(attempts) \ Members(closing) /\ closing' = Append(closing,i)
    /\ UNCHANGED <<attempts, freed, seated, previous, verified>>
Release(i) ==
    /\ i \in Members(closing) \ Members(freed) /\ freed' = Append(freed,i)
    /\ UNCHANGED <<attempts, closing, seated, previous, verified>>
Accept(i) ==
    /\ seated = {} \/ (Mode = "twice" /\ i \notin seated)
    /\ i \in Members(freed) \/ (Mode = "early" /\ i \in Members(closing))
    /\ seated' = seated \cup {i}
    /\ previous' = CASE Mode = "stale" -> <<i,0,i>>
                      [] Mode = "sender" -> Old(Head(attempts))
                      [] Mode = "closer" -> Old(Head(closing))
                      [] OTHER -> Old(i)
    /\ UNCHANGED <<attempts, closing, freed, verified>>
Verify(i) ==
    /\ verified = 0 /\ i \in seated
    /\ verified' = IF Mode = "wrong" /\ Len(freed) = 2 THEN 3-i ELSE i
    /\ UNCHANGED <<attempts, closing, freed, seated, previous>>
Next == (\E i \in Seats: Attempt(i) \/ Close(i) \/ Release(i) \/ Accept(i) \/ Verify(i))
        \/ UNCHANGED vars

Goal ==
    /\ Cardinality(seated) <= 1
    /\ seated \subseteq Members(freed)
    /\ \A i \in seated: previous = Old(i)
    /\ verified # 0 => verified \in seated /\ previous = Old(verified)
    \* Multiple vacant seats, or only the later closer has released.
    /\ Mode = "later" => ~(attempts = <<1,2>> /\ closing = <<1,2>> /\
                             freed = <<1,2>> /\ verified = 2)
    /\ Mode = "overlap" => ~(closing = <<1,2>> /\ freed = <<2>> /\ verified = 2)
=============================================================================
