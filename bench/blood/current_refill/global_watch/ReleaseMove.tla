----------------------------- MODULE ReleaseMove -----------------------------
EXTENDS Naturals
CONSTANT Mode
VARIABLES prior, claim, replaced, released, epoch, moved, peer, snap, age, result
vars == <<prior, claim, replaced, released, epoch, moved, peer, snap, age, result>>

\* A offered slot 1 at 1000 ms. B became idle at 1010, before A's
\* release stamp 1300. Older samples may acquire a lock later. A past
\* release at 1400 represents a newer clock already in history.
Max(a,b) == IF a >= b THEN a ELSE b
Init == /\ prior \in {0,1400} /\ released = prior /\ moved = 1000
        /\ claim = 1 /\ replaced = FALSE /\ epoch = 0 /\ peer = "idle"
        /\ snap = 2 /\ age \in {150,924,925,974,975} /\ result = ""

\* An expired claim may be superseded by another slot under the gate.
\* No reuse of A's global slot before this vacancy publication.
Replace ==
    /\ snap = 2 /\ epoch = 0 /\ ~replaced
    /\ replaced' = TRUE /\ claim' = 3 /\ moved' = 1150
    /\ UNCHANGED <<prior, released, epoch, peer, snap, age, result>>
Vacate ==
    LET matches == claim = 1 \/ Mode = "foreign"
    IN /\ epoch = 0 /\ epoch' = 1
       /\ claim' = IF matches THEN 0 ELSE claim
       /\ released' = IF ~matches THEN released ELSE
                        IF Mode = "older" THEN 1300 ELSE Max(released,1300)
       /\ UNCHANGED <<prior, replaced, moved, peer, snap, age, result>>
Return ==
    /\ peer = "idle" /\ result = "" /\ peer' = "busy"
    /\ UNCHANGED <<prior, claim, replaced, released, epoch, moved, snap, age, result>>

\* Snapshot under gate then history. Only assess the age guards after
\* A departs and the room refills. Collapse epoch advances to one change.
Read ==
    /\ snap = 2 /\ snap' = epoch
    /\ moved' = CASE Mode = "offer" -> moved [] Mode = "blind" -> released
                  [] OTHER -> Max(moved,released)
    /\ UNCHANGED <<prior, claim, replaced, released, epoch, peer, age, result>>
Check ==
    /\ snap # 2 /\ epoch = 1 /\ result = ""
    /\ result' = CASE snap # epoch /\ Mode # "stale" -> "retry"
                 [] peer = "busy" -> "absent"
                 [] moved < 1010 -> "uncovered"
                 [] age < 925 \/ (Mode = "strict" /\ age = 925) -> "wait"
                 [] age < 975 /\ Mode # "grace" -> "notice"
                 [] OTHER -> "ageOK"
    /\ UNCHANGED <<prior, claim, replaced, released, epoch, moved, snap, age, peer>>
Next == Replace \/ Vacate \/ Return \/ Read \/ Check \/ UNCHANGED vars

Goal ==
    /\ claim = (IF replaced THEN 3 ELSE IF epoch = 0 THEN 1 ELSE 0)
    /\ released = (IF epoch = 0 \/ replaced THEN prior ELSE Max(prior,1300))
    /\ moved >= (IF replaced THEN 1150 ELSE 1000)
    /\ result # "" =>
        result = (IF snap = 0 THEN "retry" ELSE IF peer = "busy" THEN "absent"
                  ELSE IF age <= 924 THEN "wait" ELSE IF age <= 974 THEN "notice" ELSE "ageOK")
    /\ Mode = "young" => ~(result = "wait" /\ age = 150 /\ ~replaced /\ prior = 0)
    /\ Mode = "superseded" => ~(epoch = 1 /\ replaced /\ prior = 0)
    /\ Mode = "edge" => ~(result = "notice" /\ age = 925)
    /\ Mode = "floor" => result # "ageOK"
    /\ Mode = "overlap" => result # "retry"
    /\ Mode = "returned" => result # "absent"
=============================================================================
