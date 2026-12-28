----------------------------- MODULE Pressure -----------------------------
EXTENDS Naturals
CONSTANT Mode
VARIABLES live, drains, stage, before, ready, held
vars == <<live, drains, stage, before, ready, held>>

\* One watch, one queued peer at a time and at most two rival accepts.
\* Model the outer probe, history sample, inner probe and reservation
\* as separate actions. Rival accept includes publication of the epoch.
Init == /\ live = TRUE /\ drains = 0 /\ stage = "outer"
        /\ before = 0 /\ ready = FALSE /\ held = FALSE

Rival == /\ live /\ drains < 2 /\ ~held
         /\ drains' = drains + 1 /\ live' = FALSE
         /\ UNCHANGED <<stage, before, ready, held>>

Arrive == /\ ~live /\ live' = TRUE
          /\ UNCHANGED <<drains, stage, before, ready, held>>

Outer == /\ stage = "outer" /\ live /\ stage' = "sample"
         /\ UNCHANGED <<live, drains, before, ready, held>>

Sample == /\ stage = "sample" /\ before' = drains /\ stage' = "inner"
          /\ UNCHANGED <<live, drains, ready, held>>

Inner == /\ stage = "inner" /\ stage' = "reserve"
         /\ ready' = (Mode = "cache" \/ (live /\ Mode # "edge"))
         /\ UNCHANGED <<live, drains, before, held>>

Reserve == /\ stage = "reserve" /\ stage' = "done"
           /\ held' = (ready /\ (drains = before \/ Mode = "ignore"))
           /\ UNCHANGED <<live, drains, before, ready>>

Next == Rival \/ Arrive \/ Outer \/ Sample \/ Inner \/ Reserve \/ UNCHANGED vars
Goal == /\ (held => live /\ drains = before)
        /\ (stage = "done" /\ drains = 0 => held)
        /\ ~(Mode = "witness" /\ held /\ drains = 1)
============================================================================
