------------------------------ MODULE Election ------------------------------
EXTENDS Naturals
CONSTANT Mode
VARIABLES seats, phase, noticed, sampled, used, retired, fault
vars == <<seats, phase, noticed, sampled, used, retired, fault>>

\* Two full watches reduced to one representative each. A positive
\* eligible stamp is older if smaller. Slot 1 wins a tie. A taken seat
\* has a worker but no published idle stamp. Zero means actual vacancy.
W == {1, 2}
Taken == 3
Eligible(t) == t \in W
Full == \A w \in W : seats[w] # 0
Oldest(a,b) == IF Eligible(a) /\ a <= b THEN 1
               ELSE IF Eligible(b) THEN 2 ELSE 0
Free == \A w \in W : phase[w] \notin {"reserved", "sampled"}

Init == /\ seats = <<1, 2>>
        /\ phase = <<"idle", "idle">>
        /\ noticed = <<0, 0>> /\ sampled = <<0, 0>>
        /\ used = 0 /\ retired = 0 /\ fault = "none"

\* Each watch gets at most one attempt. Moving from noticed to reserved
\* represents expiry of the existing grace. A single waiter is present
\* until consumed by a refill. Progress and elapsed time are not assumed.
Notice(w) == /\ phase[w] = "idle" /\ used = 0 /\ Full /\ Eligible(seats[w])
             /\ phase' = [phase EXCEPT ![w] = "noticed"]
             /\ noticed' = [noticed EXCEPT ![w] = seats[w]]
             /\ UNCHANGED <<seats, sampled, used, retired, fault>>
Reserve(w) == /\ phase[w] = "noticed" /\ used = 0
              /\ Free \/ Mode = "unreserved"
              /\ phase' = [phase EXCEPT ![w] = "reserved"]
              /\ UNCHANGED <<seats, noticed, sampled, used, retired, fault>>
Sample(w) == /\ phase[w] = "reserved"
             /\ sampled' = [sampled EXCEPT ![w] = seats[1]]
             /\ phase' = [phase EXCEPT ![w] = "sampled"]
             /\ UNCHANGED <<seats, noticed, used, retired, fault>>

\* Only a validated choice may commit. Under all mirror locks both
\* stamps come from the current state. The split scan uses an earlier
\* read of the first stamp. Recheck the local seat in either case.
Permit(w) == /\ Full \/ Mode = "spare"
             /\ Eligible(seats[w])
             /\ seats[w] = noticed[w] \/ Mode = "inherited"
             /\ Mode = "local" \/
                w = Oldest(IF Mode = "unlocked" THEN sampled[w] ELSE seats[1], seats[2])
Violation(w) == IF used > 0 THEN "twice"
                ELSE IF ~Full THEN "vacancy"
                ELSE IF noticed[w] # seats[w] THEN "changed"
                ELSE IF Oldest(seats[1], seats[2]) # w THEN "younger" ELSE "none"
Decide(w) == /\ phase[w] = "sampled"
             /\ phase' = [phase EXCEPT ![w] = "done"]
             /\ IF Permit(w)
                   THEN /\ used' = used + 1
                        /\ seats' = [seats EXCEPT ![w] = Taken]
                        /\ retired' = w /\ fault' = Violation(w)
                   ELSE UNCHANGED <<used, seats, retired, fault>>
             /\ UNCHANGED <<noticed, sampled>>

\* A worker can take the older client, return it without new work,
\* renew its idle stamp, or free its place. A vacancy can admit the
\* waiter without any retirement, under the same reservation.
Worker(t) == /\ seats[1] \in {1, Taken} /\ used = 0 /\ t # seats[1]
             /\ seats' = [seats EXCEPT ![1] = t]
             /\ UNCHANGED <<phase, noticed, sampled, used, retired, fault>>
Join == /\ seats[1] = 0 /\ used = 0
        /\ Free \/ Mode = "staleWaiter"
        /\ seats' = <<Taken, seats[2]>> /\ used' = 1
        /\ UNCHANGED <<phase, noticed, sampled, retired, fault>>
Next == \/ \E w \in W : Notice(w) \/ Reserve(w) \/ Sample(w) \/ Decide(w)
        \/ \E t \in 0..Taken : Worker(t)
        \/ Join
        \/ UNCHANGED vars
Goal == /\ fault = "none"
        /\ Mode # "witness" \/ retired # 1
=============================================================================
