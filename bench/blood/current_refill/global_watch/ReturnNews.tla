----------------------------- MODULE ReturnNews -----------------------------
EXTENDS Naturals
CONSTANT Mode
VARIABLES stage, arrived, delivered, consumed, bit, turns
vars == <<stage, arrived, delivered, consumed, bit, turns>>

\* One worker visit is active initially. One coalesced report can
\* consume any number of arrivals up to the current high-water mark.
Init == /\ stage = "read" /\ arrived = 0 /\ delivered = 0
        /\ consumed = 0 /\ bit = FALSE /\ turns = 0

Arrive == /\ arrived < 3 /\ arrived' = arrived + 1
          /\ UNCHANGED <<stage, delivered, consumed, bit, turns>>

Call == /\ delivered < arrived /\ delivered' = arrived
        /\ IF stage = "seat"
           THEN /\ stage' = IF Mode = "ignore" THEN "seat" ELSE "read"
                /\ turns' = turns + 1 /\ bit' = FALSE
           ELSE /\ bit' = TRUE /\ UNCHANGED <<stage, turns>>
        /\ UNCHANGED <<arrived, consumed>>

Read == /\ stage = "read"
        /\ stage' = IF arrived > consumed THEN "read" ELSE "return"
        /\ consumed' = arrived
        /\ UNCHANGED <<arrived, delivered, bit, turns>>

\* The table lock covers both checking and clearing the report and
\* deciding to seat or serve. Assume the new job reaches a worker.
PutBack == /\ stage = "return"
           /\ stage' = IF bit /\ Mode # "erase" THEN "read" ELSE "seat"
           /\ turns' = IF bit THEN turns + 1 ELSE turns
           /\ bit' = (bit /\ Mode = "sticky")
           /\ UNCHANGED <<arrived, delivered, consumed>>

Next == Arrive \/ Call \/ Read \/ PutBack \/ UNCHANGED vars
Goal == /\ (stage = "seat" => consumed >= delivered)
        /\ turns + (IF bit THEN 1 ELSE 0) <= delivered
        /\ ~(Mode = "witness" /\ stage = "read" /\ turns = 1 /\ consumed = arrived)
=============================================================================
