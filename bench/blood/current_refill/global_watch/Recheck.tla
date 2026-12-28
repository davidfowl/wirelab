----------------------------- MODULE Recheck -----------------------------
EXTENDS Naturals
CONSTANT Mode
VARIABLES age, owner, noticed, due, changed, retired, wrong
vars == <<age, owner, noticed, due, changed, retired, wrong>>

\* One initial notice, two possible owners and one change of oldest.
\* A unit is 25 ms. Both are eligible by the initial notice at 925 ms.
Init == /\ age = 37 /\ owner = 1 /\ noticed = 1 /\ due = 39
        /\ changed = FALSE /\ retired = FALSE /\ wrong = FALSE

Return == /\ ~changed /\ ~retired
          /\ changed' = TRUE /\ owner' = 2
          /\ UNCHANGED <<age, noticed, due, retired, wrong>>

Tick == /\ ~retired /\ age < due
        /\ age' = age + 1
        /\ UNCHANGED <<owner, noticed, due, changed, retired, wrong>>

Wake == /\ ~retired /\ (age = due \/ Mode = "short")
        /\ IF owner = noticed \/ Mode = "inherit"
           THEN /\ retired' = TRUE
                /\ wrong' = (owner # noticed \/ age < due)
                /\ UNCHANGED <<noticed, due>>
           ELSE /\ noticed' = owner /\ due' = age + 2
                /\ UNCHANGED <<wrong, retired>>
        /\ UNCHANGED <<age, owner, changed>>

Next == Return \/ Tick \/ Wake \/ UNCHANGED vars
Goal == ~wrong
=========================================================================
