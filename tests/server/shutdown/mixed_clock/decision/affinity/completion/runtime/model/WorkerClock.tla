--------------------------- MODULE WorkerClock ---------------------------
EXTENDS Naturals
CONSTANT Switch
VARIABLES phase, cpu, pool, before, after, overhead
vars == <<phase, cpu, pool, before, after, overhead>>

\* Successful post-check sample on thread 1. Independent initial CPU totals.
check == <<1, 5>>
Init == /\ phase = "checked" /\ cpu = <<5, 6>> /\ pool = 0
        /\ before = <<0, 0>> /\ after = <<0, 0>> /\ overhead = 0

\* Either charge one continuation unit inline or enqueue the continuation.
Inline == /\ phase = "checked" /\ phase' = "ready"
          /\ cpu' = [cpu EXCEPT ![1] = @ + 1]
          /\ UNCHANGED <<pool, before, after, overhead>>
Post == /\ phase = "checked" /\ phase' = "queued"
        /\ UNCHANGED <<cpu, pool, before, after, overhead>>
OtherWork == /\ phase = "queued" /\ pool = 0 /\ pool' = 1
             /\ cpu' = [cpu EXCEPT ![1] = @ + 1]
             /\ UNCHANGED <<phase, before, after, overhead>>

Before == /\ phase \in {"queued", "ready"}
          /\ \E w \in IF phase = "ready" THEN {1} ELSE {1,2} :
                before' = <<w, cpu[w]>>
          /\ phase' = "reset" /\ UNCHANGED <<cpu, pool, after, overhead>>

\* One unit of synchronous work. Probe or delay can consume another unit.
owner == before[1]
Reset == /\ phase = "reset" /\ phase' = "returned"
         /\ overhead' \in {0,1}
         /\ cpu' = [cpu EXCEPT ![owner] = @ + 1 + overhead']
         /\ UNCHANGED <<pool, before, after>>
After == /\ phase = "returned" /\ phase' = "done"
         /\ LET w == IF Switch THEN 3 - owner ELSE owner IN after' = <<w, cpu[w]>>
         /\ UNCHANGED <<cpu, pool, before, overhead>>

Done == phase = "done"
Step == Inline \/ Post \/ OtherWork \/ Before \/ Reset \/ After
Next == Step \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Step)
Progress == <>Done
SameWorker == Done => after[1] = owner
Accounting == (Done /\ after[1] = owner) => after[2] = before[2] + 1 + overhead

\* Ask TLC to refute each denial of a completed schedule.
Tie == Done /\ before = <<check[1], check[2] + 1>> /\ after = <<1,7>>
NoInline == ~(Tie /\ pool = 0)
NoPool == ~(Tie /\ pool = 1)
NoSwitch == ~(Done /\ owner # check[1] /\ before[2] = check[2] + 1 /\ pool = 0)
OnlyReset == Done => after[2] = before[2] + 1
===========================================================================
