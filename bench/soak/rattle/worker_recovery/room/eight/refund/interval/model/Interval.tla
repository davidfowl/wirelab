----------------------------- MODULE Interval -----------------------------
EXTENDS Naturals, FiniteSets
CONSTANT Mode
Workers == 1..2
Capacity == 2
Scale == IF Mode = "bit" THEN 2 ELSE 8
VARIABLES raw, held, selected, event, history, owed
vars == <<raw, held, selected, event, history, owed>>
Init == /\ raw = Scale * Capacity /\ held = {} /\ selected = {} /\ event = "none"
        /\ history = 0 /\ owed = {}

\* One charge unit for either a full body or a tiny chunked body.
Grant(i) ==
    /\ i \notin held \cup selected /\ raw >= Scale
    /\ raw' = raw - Scale - (IF Mode = "erase" THEN raw % Scale ELSE 0)
    /\ held' = held \cup {i} /\ event' = "grant"
    /\ UNCHANGED <<selected, history, owed>>

Refund(i) ==
    /\ i \in held
    /\ \E full \in BOOLEAN :
         LET free == raw \div Scale + 1
             count == (raw % Scale) + (IF full \/ Mode = "charge" THEN 1 ELSE 0)
             carry == CASE free = Capacity -> 0
                        [] Mode = "bit" -> IF count > 0 THEN 1 ELSE 0
                        [] OTHER -> IF count = 8 THEN 0 ELSE count
             threshold == IF Mode = "early" THEN 7 ELSE 8
             call == (count > 0 /\ free = Capacity) \/ (Mode # "bit" /\ count = threshold)
             \* Reference uses decoded bodies and outstanding owners only.
             total == history + (IF full THEN 1 ELSE 0)
             reset == held = {i} \/ total = 8
         IN /\ raw' = Scale * free + carry
            /\ selected' = IF call THEN selected \cup {i} ELSE selected
            /\ held' = held \ {i} /\ event' = IF full THEN "full" ELSE "tiny"
            /\ history' = IF reset THEN 0 ELSE total
            /\ owed' = IF reset /\ total > 0 THEN owed \cup {i} ELSE owed

\* A selected worker cannot grant again before calling cleanup.
Call(i) ==
    /\ i \in selected
    /\ event' = IF held = {} THEN "idle" ELSE "busy"
    /\ selected' = selected \ {i} /\ owed' = owed \ {i}
    /\ UNCHANGED <<raw, held, history>>

Step == \E i \in Workers : Grant(i) \/ Refund(i) \/ Call(i)
Spec == Init /\ [][Step]_vars /\ (\A i \in Workers : WF_vars(Refund(i)) /\ WF_vars(Call(i)))
Credit == raw \div Scale + Cardinality(held) = Capacity /\ held \cap selected = {}
Count == raw % Scale = history
Exact == selected = owed
Progress == \A i \in Workers :
    /\ ((i \in held) ~> (i \notin held))
    /\ ((i \in selected) ~> (i \notin selected))
Recurring == ([]<>(event = "full")) => ([]<>(event \in {"busy", "idle"}))
AlwaysIdle == event # "busy"
AlwaysReset == (history > 0) ~> (history = 0)
==========================================================================
