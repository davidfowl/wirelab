------------------------------- MODULE Wake -------------------------------
EXTENDS Naturals
CONSTANT Fault
VARIABLES mode, now, due, stage, gate, queue, filled, last, notice, unsafe
env == <<mode, now, gate, queue>>
watch == <<due, stage, filled, last, notice, unsafe>>
vars == <<env, watch>>
\* One tick = 50 ms. Observe an empty queue at 0, one burst at 1.
Init == /\ mode \in {"level","missed","failed"}
        /\ now = 0 /\ due = 0 /\ gate = "eligible" /\ queue = 0
        /\ stage = "timer" /\ filled = 0 /\ last = 0 /\ notice = 0 /\ unsafe = FALSE

Demand == gate = "eligible" /\ queue > 0
Ready == stage = "armed" /\ mode # "missed" /\ queue > 0
\* A delivered hint may go stale before welcome or before make_room.
Poll == /\ Ready /\ stage' = "event"
        /\ UNCHANGED <<env,due,filled,last,notice,unsafe>>
Wake == /\ stage = "event" /\ stage' = IF Fault = "spin" THEN "armed" ELSE "woken"
        /\ due' = IF Fault \in {"ignore","spin"} THEN due ELSE now
        /\ UNCHANGED <<env,filled,last,notice,unsafe>>

\* Only full, eligible and unclaimed scans can arm. A failed confirmation
\* clears the notice and waits the whole interval before another try.
Negative ==
    LET arm == gate = "eligible" /\ queue = 0 /\ stage # "notice"
    IN /\ stage' = IF arm /\ mode # "failed" THEN "armed" ELSE "timer"
       /\ due' = IF arm /\ mode = "failed" /\ Fault = "noTimer" THEN 99 ELSE now + 2
       /\ UNCHANGED <<notice,unsafe>>
Positive == /\ stage' = "notice" /\ notice' = now
            /\ due' = IF Fault = "early" /\ stage = "woken" THEN now ELSE now + 1
            /\ unsafe' = ~Demand
Confirm == /\ stage' = "refill" /\ due' = now + 2
           /\ unsafe' = (~Demand \/ now < notice + 1 \/ (filled > 0 /\ now < last + 2))
           /\ UNCHANGED notice
Scan == /\ stage \notin {"event","refill"} /\ now = due
        /\ IF Demand \/ (Fault = "stale" /\ stage = "woken")
           THEN IF stage = "notice" THEN Confirm ELSE Positive
           ELSE Negative
        /\ UNCHANGED <<env,filled,last>>

\* An arrival can leave after confirmation. The refill may take one tick.
Refill == /\ stage = "refill"
          /\ LET success == queue > 0
                 more == queue > 1 /\ gate = "eligible"
             IN /\ filled' = IF success THEN filled + 1 ELSE filled
                /\ queue' = IF success THEN queue - 1 ELSE queue
                /\ last' = IF success THEN now ELSE last
                /\ due' = IF more THEN (IF Fault = "rush" THEN now ELSE now + 1) ELSE due
                /\ stage' = IF more THEN "gap" ELSE "timer"
          /\ UNCHANGED <<mode,now,gate,notice,unsafe>>

Tick == /\ now < due /\ ~Ready /\ stage # "event"
        /\ stage # "refill" \/ due = now + 2
        /\ now' = now + 1
        /\ IF now = 0 THEN queue' \in 0..2 ELSE queue' = queue
        /\ UNCHANGED <<mode,gate,watch>>
Leave == /\ queue > 0 /\ queue' = queue - 1 /\ UNCHANGED <<mode,now,gate,watch>>
Change == /\ gate = "eligible" /\ gate' \in {"vacant","claimed","protected"}
          /\ UNCHANGED <<mode,now,queue,watch>>
Stop == /\ stage' = "stopped" /\ UNCHANGED <<env,due,filled,last,notice,unsafe>>

End == now = 8 \/ stage = "stopped"
Step == ~End /\ (Poll \/ Wake \/ Scan \/ Refill \/ Tick \/ Leave \/ Change \/ Stop)
Next == Step \/ (End /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Step)
Progress == <>End
Recheck == ~unsafe
Immediate == stage = "woken" => due = now
Spacing == stage = "gap" => due = last + 1
Fallback == (now = 8 /\ gate = "eligible") => queue = 0

\* Challenge the idealized schedules rather than accepting vacuous progress.
NoShortcut == ~(filled = 2 /\ last = 4 /\ mode = "level")
NoRecovery == ~(filled = 2 /\ last = 5 /\ mode = "failed")
SevenEnough == ~(now = 7 /\ stage = "refill" /\ gate = "eligible" /\ queue > 0)
=============================================================================
