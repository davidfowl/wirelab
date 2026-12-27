--------------------------- MODULE Transfer ---------------------------
EXTENDS Naturals
CONSTANT Guard
VARIABLES place, read, open, pc, empty
vars == <<place, read, open, pc, empty>>

\* Stop has closed admission. The one admitted upload already has "ab".
\* Receiving "c" needs another wait. Receiving "d" completes the exchange.
Init == /\ place = "seat" /\ read = 0 /\ open = 1
        /\ pc = "sample" /\ empty = FALSE

\* Transitions on either side of a lock boundary may be arbitrarily delayed.
Move(from, to) == /\ place = from /\ place' = to /\ UNCHANGED <<read, open>>
Worker == /\ pc # "done" /\ UNCHANGED <<pc, empty>>
          /\ \/ Move("seat", "taken")        \* Room.take
             \/ Move("taken", "slot")        \* Worker.serve publishes the peer
             \/ /\ place = "slot" /\ read' = read + 1 /\ UNCHANGED open
                /\ place' = IF read = 0 THEN "returning" ELSE "retired"
             \/ Move("returning", "seat")    \* Room.sit after the slot clears
             \/ /\ place = "retired" /\ place' = "gone"
                /\ open' = open - 1 /\ UNCHANGED read

\* Old monitor samples the seat before acquiring the shutdown lock.
\* A single snapshot of both tables would still omit a moving upload.
Sample == /\ pc = "sample" /\ pc' = "decide" /\ empty' = (place # "seat")
          /\ UNCHANGED <<place, read, open>>
Clear == /\ place # "slot"
         /\ CASE Guard = "old" -> empty
              [] Guard = "snapshot" -> place # "seat"
              [] Guard = "count" -> open = 0
Decide == /\ pc = "decide" /\ pc' = IF Clear THEN "done" ELSE "sample"
          /\ UNCHANGED <<place, read, open, empty>>

Monitor == Sample \/ Decide
Next == Worker \/ Monitor \/ (pc = "done" /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Monitor)
Drained == pc = "done" => read = 2
Prompt == (place = "gone") ~> (pc = "done")

\* Separate witnesses prevent a shorter trace from masking the other gaps.
Seated == pc = "done" => place # "seat"
Taken == pc = "done" => place # "taken"
Returning == pc = "done" => place # "returning"
=======================================================================
