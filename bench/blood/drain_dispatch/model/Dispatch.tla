----------------------------- MODULE Dispatch -----------------------------
EXTENDS Naturals, Sequences
CONSTANT Gate

\* Nonconsecutive places distinguish slot numbers from stack positions.
Stack == <<2,5,7>>
Slots == {2,5,7}
Limit == 10
NoSample == Limit + 1
VARIABLES left, previous, marked, working, drain, age, sample, grant, overlap
vars == <<left,previous,marked,working,drain,age,sample,grant,overlap>>

Init ==
    /\ left \in {2,3} /\ previous = 0 /\ marked = 0
    /\ working = {} /\ drain = 0 /\ age = 0
    /\ sample = NoSample /\ grant = FALSE /\ overlap = "none"

\* Returns left on the watch or owned by a worker are off the table.
Absent(slot) == slot \in working \/ \E i \in 1..left : slot = Stack[i]

\* Only lookups that might result in a grant need to advance the
\* observer. A rejected first read is just a stuttering step. The
\* table can change between checks. The old ordering checked drain first.
Pending(at) == Gate # "omit" /\ at < Limit /\ Absent(marked)
FirstRead ==
    /\ left > 0 /\ ~grant /\ sample = NoSample
    /\ IF Gate = "invert" THEN drain = 0 ELSE ~Pending(age)
    /\ sample' = age
    /\ UNCHANGED <<left,previous,marked,working,drain,age,grant,overlap>>

SecondRead ==
    /\ sample # NoSample
    /\ grant' = IF Gate = "invert" THEN ~Pending(sample) ELSE drain = 0
    /\ sample' = NoSample
    /\ UNCHANGED <<left,previous,marked,working,drain,age,overlap>>

\* Only the protected prefix remains. Pop its last element. Remember
\* the real previous slot independently from the candidate's marker.
Pop ==
    /\ grant /\ left > 0
    /\ LET slot == Stack[left] IN
       /\ previous' = slot
       /\ marked' = IF Gate = "index" THEN left ELSE slot
       /\ working' = working \cup {slot}
    /\ overlap' = IF previous \in working
                  THEN IF age < Limit THEN "early" ELSE "expired"
                  ELSE IF previous # 0 /\ drain = previous /\ age < Limit
                       THEN "published" ELSE "none"
    /\ left' = left - 1 /\ age' = 0 /\ grant' = FALSE
    /\ UNCHANGED <<drain,sample>>

\* One worker publishes either an ordinary seat or the sole claimed
\* drain. Claim acquisition alone does not make a closing seat visible.
Publish ==
    \E slot \in working :
        /\ working' = working \ {slot}
        /\ drain' \in (IF drain = 0 THEN {0,slot} ELSE {drain})
        /\ UNCHANGED <<left,previous,marked,age,sample,grant,overlap>>

\* Departure and successful refill are one abstract step.
Refill ==
    /\ drain # 0 /\ drain' = 0
    /\ UNCHANGED <<left,previous,marked,working,age,sample,grant,overlap>>

Tick ==
    /\ previous # 0 /\ age < Limit /\ age' = age + 1
    /\ UNCHANGED <<left,previous,marked,working,drain,sample,grant,overlap>>

Done == left = 0 /\ working = {} /\ drain = 0
Step == FirstRead \/ SecondRead \/ Pop \/ Publish \/ Refill \/ Tick
Spec == Init /\ [][Step \/ (Done /\ UNCHANGED vars)]_vars
        /\ WF_vars(Tick) /\ WF_vars(Publish) /\ WF_vars(Refill)
        /\ WF_vars(FirstRead) /\ WF_vars(SecondRead) /\ WF_vars(Pop)

Shape ==
    /\ left \in 0..3 /\ previous \in Slots \cup {0}
    /\ working \subseteq Slots /\ drain \in Slots \cup {0}
    /\ drain \notin working /\ age \in 0..Limit /\ sample \in 0..NoSample
    /\ \A i \in 1..left : Stack[i] \notin working \cup {drain}

Complete == <>Done
Protected == overlap # "early"
NoTimeout == overlap # "expired"
NoSplit == overlap # "published"
============================================================================
