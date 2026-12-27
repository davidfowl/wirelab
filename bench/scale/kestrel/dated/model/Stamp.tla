------------------------------- MODULE Stamp -------------------------------
EXTENDS Naturals
CONSTANTS Fault, Initial
Writers == 1..2
Seconds == 1..2
\* Each token stands for one distinct, correctly formatted 29-byte value.
Text == <<"A", "B">>
Empty == [key |-> 0, bytes |-> ""]
Make(s) == [key |-> s, bytes |-> Text[s]]
VARIABLES shared, pc, sample, local, copied
vars == <<shared, pc, sample, local, copied>>

Init == /\ shared \in {IF s = 0 THEN Empty ELSE Make(s) : s \in Initial}
        /\ pc = [i \in Writers |-> "sample"]
        /\ sample = [i \in Writers |-> 0]
        /\ local = [i \in Writers |-> Empty]
        /\ copied = [i \in Writers |-> ""]

Sample(i, s) ==
    /\ pc[i] = "sample"
    /\ sample' = [sample EXCEPT ![i] = s]
    /\ pc' = [pc EXCEPT ![i] = "read"]
    /\ UNCHANGED <<shared, local, copied>>

Read(i) ==
    LET hit == IF Fault = "rollback" THEN shared.key >= sample[i]
                                      ELSE shared.key = sample[i]
    IN /\ pc[i] = "read"
       /\ local' = [local EXCEPT ![i] = shared]
       /\ pc' = [pc EXCEPT ![i] = IF hit THEN "copy" ELSE "publish"]
       /\ UNCHANGED <<shared, sample, copied>>

Publish(i) ==
    /\ pc[i] = "publish"
    /\ shared' = Make(sample[i])
    /\ local' = [local EXCEPT ![i] = Make(sample[i])]
    /\ pc' = [pc EXCEPT ![i] = "copy"]
    /\ UNCHANGED <<sample, copied>>

Copy(i) ==
    /\ pc[i] = "copy"
    /\ copied' = [copied EXCEPT ![i] =
          IF Fault = "reread" THEN shared.bytes ELSE local[i].bytes]
    /\ pc' = [pc EXCEPT ![i] = "done"]
    /\ UNCHANGED <<shared, sample, local>>

Done == \A i \in Writers : pc[i] = "done"
Step == \E i \in Writers : (\E s \in Seconds : Sample(i, s))
                          \/ Read(i) \/ Publish(i) \/ Copy(i)
Next == Step \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Step)
Fresh == \A i \in Writers : pc[i] = "done" => copied[i] = Text[sample[i]]
Progress == <>Done
=============================================================================
