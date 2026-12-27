------------------------------- MODULE Pair -------------------------------
EXTENDS Naturals, Sequences
CONSTANTS Policy, Limit
\* Identities in welcome's processing order. Only 9 is unrelated work.
PairOnly == <<7,2>>
Mixed == <<7,9,2>>
Long == <<7,2,5,1,3,4,8,6>>
Items(s) == {s[i] : i \in 1..Len(s)}

VARIABLES batch, most, n, due, joined, held, shared, popped, seed, time, leader
vars == <<batch,most,n,due,joined,held,shared,popped,seed,time,leader>>

Init ==
    /\ batch \in (IF Limit = 0 THEN {PairOnly,Mixed,<<7,2,9,5>>,Long} ELSE {PairOnly})
    /\ most \in (IF Limit = 0 THEN {1,9} ELSE {Limit}) /\ n = 0 /\ due = <<>> /\ held = 0
    /\ joined = <<>> /\ shared = <<>> /\ popped = <<>>
    /\ seed = FALSE /\ time = 0 /\ leader = "queued"

\* One watch owns the swap loop. TLA+ indexes from one. Stopping
\* after held swaps leaves the ordinary leader below the carried item.
RECURSIVE Insert(_,_,_,_)
Insert(s, x, k, limit) ==
    IF k > limit THEN Append(s,x)
    ELSE Insert([s EXCEPT ![k] = x],s[k],k+1,limit)

Collect ==
    /\ n < Len(batch) /\ n' = n + 1
    /\ LET x == batch[n+1]
           join == x # 9 /\ seed /\ time = 0 /\ Len(due) = held + 1
           send == ~join /\ Len(due)-held >= most
           last == IF Policy = "short" THEN held ELSE Len(due)
       IN /\ seed' = (seed \/ (n = 0 /\ Policy # "old"))
          /\ due' = IF join THEN Insert(due,x,1,last)
                    ELSE IF send THEN due ELSE Append(due,x)
          /\ joined' = IF join THEN Append(joined,x) ELSE joined
          /\ held' = IF join THEN held+1 ELSE held
          /\ shared' = IF send THEN Append(shared,x) ELSE shared
    /\ UNCHANGED <<batch,most,popped,time,leader>>

\* Collapse the previous publication model to its first protected
\* release. Later protected pops stand for successful ordinary grants.
Allowed == leader = "clear" \/ time = 750 \/ (time = 100 /\ leader = "away")
Pop ==
    /\ n = Len(batch) /\ Len(due) > 0
    /\ LET x == due[Len(due)]
           gated == Len(due) = held
       IN /\ (~gated \/ Allowed \/ Policy = "bypass")
          /\ popped' = Append(popped,x) /\ due' = SubSeq(due,1,Len(due)-1)
          /\ held' = IF gated THEN held-1 ELSE held
          /\ leader' = IF x = 7 THEN "away" ELSE leader
    /\ UNCHANGED <<batch,most,n,joined,shared,seed,time>>

Return ==
    /\ leader \in {"away","drain"}
    /\ leader' \in (IF leader = "away" THEN {"drain","clear"} ELSE {"clear"})
    /\ UNCHANGED <<batch,most,n,due,joined,held,shared,popped,seed,time>>
Tick ==
    /\ time < 750 /\ n > 0
    /\ time' = IF time = 0 THEN 100 ELSE 750
    /\ UNCHANGED <<batch,most,n,due,joined,held,shared,popped,seed,leader>>

Done == n = Len(batch) /\ due = <<>>
Step == ~Done /\ (Collect \/ Pop \/ Return \/ Tick)
Spec == Init /\ [][Step \/ (Done /\ UNCHANGED vars)]_vars /\ WF_vars(Step)
Complete == <>Done
Conserved ==
    /\ Items(due \o shared \o popped) = Items(SubSeq(batch,1,n))
    /\ Len(due)+Len(shared)+Len(popped) = n
    /\ held <= Len(due) /\ Len(due)-held <= most
FIFO ==
    LET dispatched == SelectSeq(popped,LAMBDA x : x \in Items(joined))
    IN /\ Len(dispatched)+held = Len(joined)
       /\ dispatched = SubSeq(joined,1,Len(dispatched))
       /\ \A k \in 1..held : due[k] = joined[Len(joined)+1-k]
Protected ==
    /\ (time = 0 /\ leader # "clear" =>
          Items(joined) \cap Items(popped) = {})
    /\ (time = 0 /\ batch = PairOnly /\ leader # "clear" =>
          2 \notin Items(shared \o popped))
    /\ (time = 0 /\ batch = Long /\ n > 0 => Len(joined) = n-1)
    /\ (held > 0 /\ leader = "queued" => Len(due) > held /\ due[held+1] = 7)
    /\ (time = 0 /\ batch = Mixed /\ most = 1 /\ n = 3 =>
          joined = <<2>> /\ shared = <<9>>)
NoMix == ~(time = 0 /\ batch = Mixed /\ most = 9 /\ popped = <<2>>)
NoExpiry == ~(batch = PairOnly /\ joined = <<2>> /\ time = 100 /\ leader = "away" /\ Done)
NoFull == ~(Len(joined) = 7 /\ held = 7 /\ most = 1)
=============================================================================
