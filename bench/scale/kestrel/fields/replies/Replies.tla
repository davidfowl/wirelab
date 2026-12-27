---------------------------- MODULE Replies ----------------------------
EXTENDS Naturals
CONSTANT Fault
Clients == 1..2
Codes == 0..5
\* Distinct bytes under distinct codes. Store construction precedes all requests.
VARIABLES phase, wanted, retained, slot, written
vars == <<phase, wanted, retained, slot, written>>

Init == /\ phase = [i \in Clients |-> "select"]
        /\ wanted \in [Clients -> Codes]
        /\ retained = [i \in Clients |-> 0]
        /\ slot = 0
        /\ written = [i \in Clients |-> 0]

Pick(i) ==
    LET code == IF Fault = "alias" /\ wanted[i] = 4 THEN 3 ELSE wanted[i]
    IN /\ phase[i] = "select"
       /\ retained' = [retained EXCEPT ![i] = code]
       /\ slot' = IF Fault = "overwrite" THEN code ELSE slot
       /\ phase' = [phase EXCEPT ![i] = "write"]
       /\ UNCHANGED <<wanted, written>>

Write(i) ==
    /\ phase[i] = "write"
    /\ written' = [written EXCEPT ![i] =
        IF Fault = "overwrite" THEN slot ELSE retained[i]]
    /\ phase' = [phase EXCEPT ![i] = "done"]
    /\ UNCHANGED <<wanted, retained, slot>>

Done == \A i \in Clients : phase[i] = "done"
Step == \E i \in Clients : Pick(i) \/ Write(i)
Next == Step \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Step)
Correct == \A i \in Clients : phase[i] = "done" => written[i] = wanted[i]
Progress == <>Done
=========================================================================
