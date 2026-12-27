------------------------------ MODULE Handoff ------------------------------
EXTENDS Naturals
CONSTANT Fault
VARIABLES phase, returned, ticks, repeated, old, wasHeld, replacement
control == <<phase, returned, ticks, repeated>>
vars == <<control, old, wasHeld, replacement>>

\* A reads peer 1. Peer 2 can go to either generation. Peer 3 arrives
\* after handback. A owns every descriptor from accept through retirement.
Init == /\ phase = "live" /\ returned = FALSE /\ ticks = 2 /\ repeated = FALSE
        /\ old = <<"head", "absent">> /\ wasHeld = FALSE /\ replacement = {}
Open == phase \in {"live", "preparing"}
Retired(i) == old[i] \in {"absent", "done", "dropped"}
Empty == Retired(1) /\ Retired(2)
Owned == {i \in 1..2 : old[i] # "absent"}
Done == ~Open /\ Empty /\ Owned \cup replacement = 1..3

\* Prepare and TakeOld are ordered by the accept mutex. Publishing the
\* return does not wait for the worker to put its accepted peer in the room.
Phase(p) == phase' = p /\ UNCHANGED <<returned, ticks, repeated, old, wasHeld, replacement>>
Prepare == phase = "live" /\ Phase("preparing")
Return == phase # "live" /\ ~returned /\ returned' = TRUE
          /\ UNCHANGED <<phase, ticks, repeated, old, wasHeld, replacement>>
Stop == Open /\ Fault # "timerOnly" /\ Phase("stop")
Last == phase = "preparing" /\ (Empty \/ (Fault = "miss" /\ Retired(1))) /\ Phase("last")
Tick == /\ phase = "preparing" /\ ticks' = ticks - 1
        /\ phase' = IF ticks = 1 THEN "expired" ELSE phase
        /\ UNCHANGED <<returned, repeated, old, wasHeld, replacement>>
Repeat == /\ phase = "preparing" /\ ~repeated /\ repeated' = TRUE
          /\ ticks' = IF Fault = "renew" THEN 2 ELSE ticks
          /\ UNCHANGED <<phase, returned, old, wasHeld, replacement>>

Move(i, state) == /\ old' = [old EXCEPT ![i] = state]
                  /\ UNCHANGED <<control, wasHeld, replacement>>
TakeOld == /\ old[2] = "absent" /\ 2 \notin replacement
           /\ (phase = "live" \/ (Fault = "steal" /\ phase = "preparing"))
           /\ Move(2, "won")
Seat == old[2] = "won" /\ Open /\ Retired(1) /\ Move(2, "head")
Hold == /\ old[2] = "won" /\ Open /\ ~Retired(1)
        /\ old' = [old EXCEPT ![2] = "spare"] /\ wasHeld' = TRUE
        /\ UNCHANGED <<control, replacement>>
Promote == old[2] = "spare" /\ Open /\ (Retired(1) \/ Fault = "crowd") /\ Move(2, "head")
Admit(i) == old[i] = "head" /\ (Open \/ Fault = "late") /\ Move(i, "active")
Finish(i) == old[i] = "active" /\ Move(i, "done")
Drop(i) == /\ old[i] \in {"won", "spare", "head"}
           /\ (~Open \/ (Fault = "early" /\ phase = "preparing")) /\ Move(i, "dropped")

TakeNew == /\ (returned \/ (Fault = "rush" /\ phase = "preparing"))
           /\ LET queued == old[2] = "absent" \/ (Fault = "share" /\ old[2] = "spare")
                  peer == IF queued /\ 2 \notin replacement THEN 2 ELSE 3
              IN peer \notin replacement /\ replacement' = replacement \cup {peer}
           /\ UNCHANGED <<control, old, wasHeld>>

Work == Prepare \/ Return \/ Stop \/ Last \/ Tick \/ Repeat \/ TakeOld \/ Seat \/ Hold
        \/ Promote \/ TakeNew \/ (\E i \in 1..2 : Admit(i) \/ Finish(i) \/ Drop(i))
Spec == Init /\ [][Work \/ (Done /\ UNCHANGED vars)]_vars /\ WF_vars(Work)
Progress == <>Done
Queue == (returned /\ old[2] = "absent") ~> (2 \in replacement)
NewGate == replacement # {} => returned
Exclusive == Owned \cap replacement = {}
Capacity == old[2] \in {"head", "active"} => Retired(1)
LastRetired == phase = "last" => Empty
NoEarlyDrop == Open => (\A i \in 1..2 : old[i] # "dropped")
NoRenewal == [][ticks' <= ticks]_vars
AcceptGate == [][(old[2] = "absent" /\ old'[2] # "absent") => phase = "live"]_vars
HeadGate == [][(\E i \in 1..2 : old[i] # "active" /\ old'[i] = "active") => Open]_vars

\* Negated witnesses. Require the overlap, delayed accept and drain loss.
NoOverlap == [][~(phase = "preparing" /\ 2 \in replacement
                  /\ old[1] = "head" /\ old'[1] = "active")]_vars
NoRace == ~(phase = "preparing" /\ 3 \in replacement /\ old[2] = "won")
NoPromotion == ~(phase = "preparing" /\ wasHeld /\ old[2] = "active")
NoExpiry == phase # "expired"
NoLast == phase # "last"
NoSpareLoss == ~(phase = "stop" /\ wasHeld /\ old[2] = "dropped")
=============================================================================
