------------------------ MODULE NaturalVacancy ------------------------
EXTENDS Naturals
CONSTANT Mode
VARIABLES seats, phase, reserved, epoch, before, ready, full, decision,
          late, contenders, accepted
vars == <<seats, phase, reserved, epoch, before, ready, full, decision,
          late, contenders, accepted>>

\* Start after Election: both rooms full, one waiter, oldest idle
\* seat 1 confirmed and reserved. Its table is held through Release.
\* Zero is vacant. A detached or dispatched guest still occupies a
\* slot. Epoch counts only room 2's single natural departure.
Detached == 3
New == 4
Full == seats[1] # 0 /\ seats[2] # 0
Init == /\ seats = <<1, 2>> /\ phase = "confirmed" /\ reserved = TRUE
        /\ epoch = 0 /\ before = TRUE /\ ready = FALSE /\ full = TRUE
        /\ decision = "none" /\ late = FALSE
        /\ contenders = {} /\ accepted = 0

\* The rival publication lock is released before the history update.
\* Its own table stays locked through Bump. Neither requires the gate.
Depart ==
    /\ seats[2] = 2 /\ seats' = [seats EXCEPT ![2] = 0]
    /\ late' = (phase = "apply" /\ decision = "retire")
    /\ UNCHANGED <<phase, reserved, epoch, before, ready, full, decision,
                   contenders, accepted>>

Bump ==
    /\ seats[2] = 0 /\ epoch = 0 /\ epoch' = 1
    /\ UNCHANGED <<seats, phase, reserved, before, ready, full, decision,
                   late, contenders, accepted>>

Stand ==
    /\ phase = "confirmed" /\ phase' = "poll" /\ before' = Full
    /\ seats' = [seats EXCEPT ![1] = Detached]
    /\ UNCHANGED <<reserved, epoch, ready, full, decision, late, contenders, accepted>>

\* A readable result (including a poll error treated as ready) wins.
Poll(result) ==
    LET call == result /\ Mode # "ignore"
    IN /\ phase = "poll" /\ ready' = result
       /\ phase' = IF call THEN "apply" ELSE "inspect"
       /\ decision' = IF call THEN "dispatch" ELSE "none"
       /\ UNCHANGED <<seats, reserved, epoch, before, full, late, contenders, accepted>>

\* The all-mirror inspection after the final poll is the decision
\* point. The actual retirement and its zero publication happen later.
Inspect ==
    LET permit == CASE Mode = "always" -> TRUE
                    [] Mode = "early" -> before
                    [] Mode = "epoch" -> epoch = 0
                    [] OTHER -> Full
    IN /\ phase = "inspect" /\ phase' = "apply" /\ full' = Full
       /\ decision' = IF permit THEN "retire" ELSE "reseat"
       /\ UNCHANGED <<seats, reserved, epoch, before, ready, late, contenders, accepted>>

Apply ==
    LET owner == CASE decision = "retire" -> 0
                   [] decision = "reseat" /\ Mode # "forget" -> 1
                   [] OTHER -> Detached
    IN /\ phase = "apply" /\ phase' = "finish"
       /\ seats' = [seats EXCEPT ![1] = owner]
       /\ UNCHANGED <<reserved, epoch, before, ready, full, decision, late, contenders, accepted>>

Release ==
    /\ phase = "finish" /\ phase' = "released" /\ reserved' = FALSE
    /\ UNCHANGED <<seats, epoch, before, ready, full, decision, late, contenders, accepted>>

\* A vacancy authorizes an attempt, not a successful accept. Both
\* rooms may pass may_take before either consumes the only waiter.
Try(w) ==
    /\ seats[w] = 0 /\ w \notin contenders /\ accepted = 0
    /\ IF w = 1 THEN phase = "released" ELSE epoch = 1
    /\ ~reserved \/ Mode = "bypass"
    /\ contenders' = contenders \cup {w}
    /\ UNCHANGED <<seats, phase, reserved, epoch, before, ready, full,
                   decision, late, accepted>>

Accept(w) ==
    /\ w \in contenders /\ (accepted = 0 \/ Mode = "twice")
    /\ accepted' = w /\ contenders' = contenders \ {w}
    /\ seats' = [seats EXCEPT ![w] = New]
    /\ UNCHANGED <<phase, reserved, epoch, before, ready, full, decision, late>>

Next == Depart \/ Bump \/ Stand \/ (\E r \in BOOLEAN: Poll(r))
        \/ Inspect \/ Apply \/ Release \/ (\E w \in 1..2: Try(w) \/ Accept(w))
        \/ UNCHANGED vars

Goal ==
    /\ (reserved => accepted = 0)
    /\ (seats[1] # New \/ seats[2] # New)
    /\ (decision # "none" =>
         decision = (IF ready THEN "dispatch" ELSE IF full THEN "retire" ELSE "reseat"))
    /\ (phase \in {"finish", "released"} /\ accepted # 1 =>
         seats[1] = (IF ready THEN Detached ELSE IF full THEN 0 ELSE 1))
    \* Reachability: a zero published before the check cancels, but
    \* one between the check and Apply can leave two acceptors racing.
    /\ (Mode = "window" => ~(phase = "finish" /\ before /\ epoch = 0 /\ decision = "reseat"))
    /\ (Mode = "cancel" => ~(decision = "reseat" /\ accepted = 2))
    /\ (Mode = "dispatch" => ~(decision = "dispatch" /\ accepted = 2))
    /\ (Mode = "owner" => ~(late /\ accepted = 1 /\ contenders = {2}))
    /\ (Mode = "rival" => ~(late /\ accepted = 2 /\ contenders = {1}))
===========================================================================
