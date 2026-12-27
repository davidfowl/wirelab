------------------------------- MODULE Eligible -------------------------------
EXTENDS Naturals
CONSTANT Fault
VARIABLES since, first, context, due, phase, change, notice, turn
vars == <<since,first,context,due,phase,change,notice,turn>>
Max(a,b) == IF a > b THEN a ELSE b
\* Milliseconds. Full at t = 1000. Both initial owners qualify at 1050.
Moved == IF since = 450 THEN 650 ELSE 0
Ready(m) == IF m = 0 \/ m < since THEN since + 100
            ELSE Max(since + 600, m + 400)
Floor == Max(Ready(Moved),first + 100)

Init ==
    /\ since \in {450,950} /\ first \in {0,980}
    /\ context \in {"initial","pending","claimed"}
    /\ due = IF Fault = "old" \/ (context # "initial" /\ Fault # "always")
             THEN 1100 ELSE IF Fault = "first" THEN Ready(Moved) ELSE Floor
    /\ phase = "wait" /\ notice = 0 /\ turn = 0 /\ change = "none"

\* One competing event, before either sample. A new move at or after
\* t = 1000 postpones eligibility beyond this entire prefix.
Compete ==
    /\ change = "none" /\ change' \in {"empty","read","blocked",
                        IF phase = "wait" THEN "move" ELSE "renew"}
    /\ UNCHANGED <<since,first,context,due,phase,notice,turn>>

Gates(t) == t >= Ready(IF change \in {"move","renew"} THEN 1000 ELSE Moved)
            /\ change \notin {"empty","blocked"}

\* A timer only schedules a look. Do not predict the queue from Init.
Look ==
    /\ phase = "wait"
    /\ \E t \in {due,due+20} :
         LET positive == Gates(t) \/ (Fault = "stale" /\ change = "move")
         IN /\ notice' = IF positive THEN t ELSE 0
            /\ phase' = IF positive THEN "confirm" ELSE "end"
    /\ UNCHANGED <<since,first,context,due,change,turn>>

Confirm ==
    /\ phase = "confirm"
    /\ LET t == notice + (IF Fault = "grace" THEN 49 ELSE 50)
           valid == Gates(t) \/ (Fault = "cached" /\ change = "empty")
           quiet == change # "read" \/ Fault = "skip"
       IN turn' = IF valid /\ quiet THEN t ELSE 0
    /\ phase' = "end"
    /\ UNCHANGED <<since,first,context,due,change,notice>>

End == phase = "end"
Step == ~End /\ (Compete \/ Look \/ Confirm)
Next == Step \/ (End /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Step)
Progress == <>End
Timing == Floor <= due /\ due <= 1100 /\ (context # "initial" => due = 1100)
Earliest == context = "initial" => due = Floor
Fresh == notice # 0 => change # "move"
Safe == turn # 0 => Gates(turn) /\ change # "read" /\ turn >= notice + 50
Live == End /\ change = "none" => turn # 0
===============================================================================
