--------------------------- MODULE Handoff ---------------------------
EXTENDS Naturals, FiniteSets
CONSTANT Targeted
VARIABLES phase, taken, wave, overlap
vars == <<phase, taken, wave, overlap>>

Workers == 1..2
At(p) == {w \in Workers : phase[w] = p}
Window == At("retired") \cup At("calling") \cup At("returned")

\* Two retiring full uploads, one replacement connection.
Init == /\ phase = [w \in Workers |-> "old"]
        /\ taken = 2 /\ wave = "absent" /\ overlap = FALSE

Leave(w) == /\ phase[w] = "old"
            /\ phase' = [phase EXCEPT ![w] = "left"]
            /\ taken' = taken - 1
            /\ UNCHANGED <<wave, overlap>>

Move(w, before, after) ==
    /\ phase[w] = before
    /\ phase' = [phase EXCEPT ![w] = after]
    /\ UNCHANGED <<taken, wave, overlap>>

Retire(w) == Move(w, "left", "retired")
Call(w) == Targeted /\ Move(w, "retired", "calling")
Return(w) == Move(w, "calling", "returned")
Finish(w) == Move(w, IF Targeted THEN "returned" ELSE "retired", "ready")

Connect == /\ wave = "absent" /\ wave' = "waiting"
           /\ UNCHANGED <<phase, taken, overlap>>

Accept(w) == /\ wave = "waiting" /\ phase[w] = "ready"
             /\ wave' = "accepted"
             /\ phase' = [phase EXCEPT ![w] = "accepted"]
             /\ overlap' = (At("calling") # {})
             /\ UNCHANGED taken

Enter(w) == /\ phase[w] = "accepted" /\ taken < 2
            /\ phase' = [phase EXCEPT ![w] = "new"]
            /\ wave' = "admitted" /\ taken' = taken + 1
            /\ UNCHANGED overlap

Step == Connect \/ (\E w \in Workers :
          Leave(w) \/ Retire(w) \/ Call(w) \/ Return(w) \/ Finish(w)
          \/ Accept(w) \/ Enter(w))
Done == wave = "admitted" /\ Cardinality(At("ready")) = 1
Next == Step \/ (Done /\ UNCHANGED vars)
Base == Init /\ [][Next]_vars
Spec == Base /\ WF_vars(Step)
Progress == <>Done

Accounting ==
    /\ taken = Cardinality(At("old") \cup At("new"))
    /\ Cardinality(Window) + taken <= 2
    /\ (wave = "accepted" => taken < 2)
    /\ (~Targeted => At("calling") = {} /\ ~overlap)

\* Deliberately stronger claims. Each must fail in the indicated run.
WindowMeansCall == wave = "waiting" => Window = At("calling")
NeverAllCleaning == wave = "waiting" /\ taken = 0 => At("calling") # Workers
CleanupBlocksAccept == ~overlap
=======================================================================
