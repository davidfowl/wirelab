----------------------------- MODULE Spare -----------------------------
EXTENDS Naturals
CONSTANT Mode
VARIABLES live, spare, phase, displaced
vars == <<live, spare, phase, displaced>>

(* Two one-place rooms. Room 1 stays full. Room 2 can enter or leave,
   with a separate update of the global counter. The worker at room
   1 tries admission once. Check the state at that sample only. *)
Init == /\ live \in {0, 1}
        /\ spare = 1 - live
        /\ phase = "idle" /\ displaced = FALSE

Enter == /\ phase = "idle" /\ live = 0
         /\ live' = 1 /\ phase' = "entered"
         /\ UNCHANGED <<spare, displaced>>
Charge == /\ phase = "entered"
          /\ spare' = spare - 1 /\ phase' = "idle"
          /\ UNCHANGED <<live, displaced>>
Refund == /\ phase = "idle" /\ live = 1
          /\ spare' = spare + 1 /\ phase' = "refunded"
          /\ UNCHANGED <<live, displaced>>
Leave == /\ phase = "refunded"
         /\ live' = 0 /\ phase' = "idle"
         /\ UNCHANGED <<spare, displaced>>
Decide == /\ phase # "done"
          /\ displaced' = (Mode = "local" \/ spare = 0)
          /\ phase' = "done"
          /\ UNCHANGED <<live, spare>>
Next == Enter \/ Charge \/ Refund \/ Leave \/ Decide \/ UNCHANGED vars
Goal == /\ spare \in {0, 1} /\ (spare = 0 => live = 1)
        /\ (displaced => live = 1)
=========================================================================
