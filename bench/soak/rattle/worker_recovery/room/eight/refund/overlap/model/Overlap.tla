---------------------------- MODULE Overlap ----------------------------
EXTENDS Naturals, FiniteSets, Sequences
CONSTANTS Last, Fault
Pair == {"tiny", "full"}
First == IF Last = "full" THEN "tiny" ELSE "full"
Workers == 8
Budget == 8

\* Start after Continue on the tiny request and six interchangeable full ones.
VARIABLES remaining, echoes, phase, reads, finals, calls
vars == <<remaining, echoes, phase, reads, finals, calls>>
Init == /\ remaining = 6 /\ echoes = 0 /\ reads = <<>>
        /\ phase = [i \in Pair |-> IF i = "tiny" THEN "held" ELSE "new"]
        /\ finals = <<>> /\ calls = 0

N == Len(reads)
Free == Budget - (remaining + Cardinality({i \in Pair : phase[i] \in {"held", "reply"}}))
\* Conservatively allow one worker through each checked successor.
Busy == 6 - echoes + Cardinality({i \in Pair : phase[i] \notin {"new", "done"}})

Ready == CASE N = 0 -> TRUE
           [] N = 1 -> echoes = 6
           [] N = 2 -> phase["full"] = "held"
           [] N = 3 -> phase[First] = "done" \/ (Fault = "skip" /\ phase[First] = "reply")
           [] N = 4 -> \A i \in Pair : phase[i] = "done"
           [] OTHER -> FALSE
Probe == /\ Ready /\ Busy < Workers /\ reads' = Append(reads, Free)
         /\ UNCHANGED <<remaining, echoes, phase, finals, calls>>

\* No prefix refund can fill the budget while the tiny body is pending.
Batch == /\ N = 1 /\ remaining > 0 /\ remaining' = remaining - 1
         /\ UNCHANGED <<echoes, phase, reads, finals, calls>>
Echo == /\ echoes < 6 - remaining /\ echoes' = echoes + 1
        /\ UNCHANGED <<remaining, phase, reads, finals, calls>>
Grant == /\ N = 2 /\ phase["full"] = "new" /\ Busy < Workers /\ Free > 0
         /\ Fault # "early" \/ phase["tiny"] = "done"
         /\ phase' = [phase EXCEPT !["full"] = "held"]
         /\ UNCHANGED <<remaining, echoes, reads, finals, calls>>

Reply(i) == /\ phase[i] = "held"
            /\ (N = 3 /\ i = First) \/ (N = 4 /\ i = Last)
               \/ (Fault = "early" /\ N = 2 /\ i = "tiny")
            /\ phase' = [phase EXCEPT ![i] = "reply"]
            /\ UNCHANGED <<remaining, echoes, reads, finals, calls>>

\* Free is the old value of fetch_add. Save the decision for the later call.
Refund(i) == /\ phase[i] = "reply"
             /\ LET last == Free + 1 = Budget IN
                  /\ finals' = IF last THEN Append(finals, i) ELSE finals
                  /\ phase' = [phase EXCEPT ![i] =
                       IF last /\ (i = "full" \/ Fault = "charge") THEN "trim" ELSE "keep"]
             /\ UNCHANGED <<remaining, echoes, reads, calls>>
Successor(i) == /\ phase[i] \in {"trim", "keep"}
                /\ calls' = calls + (IF phase[i] = "trim" THEN 1 ELSE 0)
                /\ phase' = [phase EXCEPT ![i] = "done"]
                /\ UNCHANGED <<remaining, echoes, reads, finals>>

Step == Probe \/ Batch \/ Echo \/ Grant \/ (\E i \in Pair : Reply(i) \/ Refund(i) \/ Successor(i))
Done == N = 5
Next == Step \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Step)
Progress == <>Done
Room == /\ Free \in 0..Budget /\ Busy < Workers
        /\ (N = 1 /\ remaining > 0 => Free + 1 < Budget)
Readings == reads = SubSeq(<<1,7,6,7,8>>, 1, N)
Owner == Done => finals = <<Last>>
Cleanup == Done => calls = (IF Last = "full" THEN 1 ELSE 0)
=========================================================================
