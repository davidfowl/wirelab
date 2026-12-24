----------------------------- MODULE Forward -----------------------------
EXTENDS Naturals, Sequences
CONSTANT Fault
VARIABLES sent, relayed, seen
vars == <<sent, relayed, seen>>

\* The first two requests in the forward observer's OPTIONS * schedule.
\* Message boundaries and FIFO links are assumed, with independent readers.
Names == <<"first.test", "origin.test">>
Paths == <<"/first", "">>
Wanted == <<"/first", "*">>
Init == sent = <<>> /\ relayed = <<>> /\ seen = <<>>

Client ==
    /\ Len(sent) < 2
    /\ LET i == Len(sent) + 1
           name == IF Fault = "stale" /\ i = 2 THEN Names[1] ELSE Names[i]
           field == IF Fault = "peer" THEN "proxy.test:8080" ELSE name
           path == IF Fault = "slash" /\ i = 2 THEN "/" ELSE Paths[i]
       IN sent' = Append(sent, [authority |-> name, host |-> field, path |-> path])
    /\ UNCHANGED <<relayed, seen>>

\* RFC 9112 §§3.2.2, 3.2.4. The last proxy replaces the entire Host field.
Proxy ==
    /\ Len(relayed) < Len(sent)
    /\ LET msg == sent[Len(relayed) + 1]
           path == IF msg.path = "" THEN "*" ELSE msg.path
       IN relayed' = Append(relayed, <<msg.authority, path>>)
    /\ UNCHANGED <<sent, seen>>
Origin ==
    /\ Len(seen) < Len(relayed)
    /\ seen' = Append(seen, relayed[Len(seen) + 1])
    /\ UNCHANGED <<sent, relayed>>

Done == Len(seen) = 2
Work == Client \/ Proxy \/ Origin
Next == Work \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)
Agreement == \A i \in 1..Len(sent) : sent[i].host = sent[i].authority
Destination == \A i \in 1..Len(seen) : seen[i][1] = Names[i]
Resource == \A i \in 1..Len(seen) : seen[i][2] = Wanted[i]
Progress == <>Done
==========================================================================
