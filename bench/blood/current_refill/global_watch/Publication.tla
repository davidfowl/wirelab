-------------------------- MODULE Publication --------------------------
EXTENDS Naturals
CONSTANT Mode
VARIABLES seats, mirror, phase
vars == <<seats, mirror, phase>>
Vacant == 0
Busy == 3
\* One partition, one incumbent, one last place. Other partitions
\* are full and unchanging. The owner alone mutates under the table
\* lock in phases 1 and 2. Other watches can read between stores.
Init == /\ seats = <<1, Vacant>> /\ mirror = <<0, 0>>
        /\ phase = 0
Take == /\ phase = 0
        /\ seats' = <<seats[1], 2>> /\ phase' = 1
        /\ UNCHANGED <<mirror>>
Prepare == /\ phase = 1
           /\ mirror' = <<IF Mode = "assumeIdle" THEN 1 ELSE seats[1], 0>>
           /\ phase' = 2
           /\ UNCHANGED <<seats>>
Publish == /\ phase = 2
           /\ mirror' = <<mirror[1], seats[2]>> /\ phase' = 3
           /\ UNCHANGED <<seats>>
Worker == /\ phase \in {0,3}
          /\ seats' = <<IF seats[1] = Busy THEN 1 ELSE Busy, seats[2]>>
          /\ mirror' = IF phase = 3 /\ Mode # "skipLater" THEN seats' ELSE mirror
          /\ UNCHANGED <<phase>>
Next == Take \/ Prepare \/ Publish \/ Worker \/ UNCHANGED vars
Goal == /\ phase = 3 => mirror = seats
        /\ phase < 3 => mirror[2] = Vacant
        /\ Mode # "visible" \/ ~(phase = 3 /\ seats[1] = Busy)
=========================================================================
