------------------------- MODULE Switch -------------------------
EXTENDS Naturals, Sequences
CONSTANT Fault
VARIABLES kind, reply, emitted, buffered, decision, relayed, payload, accepted, output
vars == <<kind,reply,emitted,buffered,decision,relayed,payload,accepted,output>>
\* Index 1 is the CR ending a blank line, 2 is its LF.
\* 3 and 4 stand for distinct opaque bytes after the head.
Init == /\ kind \in {"connect","upgrade","ordinary"}
        /\ reply \in {"2xx","selected","other","403","advertised"}
        /\ emitted = 0 /\ buffered = 0 /\ decision = "pending"
        /\ relayed = 0 /\ payload = <<>>
        /\ accepted = FALSE /\ output = <<>>
Eligible == <<kind,reply>> \in {<<"connect","2xx">>,<<"connect","advertised">>,<<"upgrade","selected">>}
Origin == /\ emitted < 4 /\ emitted' = emitted+1
          /\ UNCHANGED <<kind,reply,buffered,decision,relayed,payload,accepted,output>>
Read == /\ buffered < emitted /\ buffered' \in (buffered+1)..emitted
        /\ UNCHANGED <<kind,reply,emitted,decision,relayed,payload,accepted,output>>
Decide == /\ decision = "pending" /\ buffered >= (IF Fault = "cr" THEN 1 ELSE 2)
          /\ decision' = IF (IF kind = "connect" THEN reply \in {"2xx","advertised"}
                            ELSE IF kind = "ordinary" THEN Fault = "unsolicited" /\ reply = "selected"
                            ELSE reply = "selected" \/ (Fault = "advert" /\ reply = "advertised") \/ (Fault = "token" /\ reply = "other"))
                         THEN "switch" ELSE "refuse"
          /\ relayed' = IF Fault = "discard" THEN buffered ELSE 2
          /\ UNCHANGED <<kind,reply,emitted,buffered,payload,accepted,output>>
Relay == /\ decision = "switch" /\ relayed < buffered
         /\ relayed' = relayed+1 /\ payload' = Append(payload,relayed+1)
         /\ UNCHANGED <<kind,reply,emitted,buffered,decision,accepted,output>>
Accept == /\ decision = "switch" /\ ~accepted
          /\ accepted' = TRUE
          /\ UNCHANGED <<kind,reply,emitted,buffered,decision,relayed,payload,output>>
Deliver == /\ accepted /\ Len(output) < Len(payload)
           /\ output' = Append(output,payload[Len(output)+1])
           /\ UNCHANGED <<kind,reply,emitted,buffered,decision,relayed,payload,accepted>>
Done == decision = "refuse" \/ (accepted /\ relayed = 4 /\ output = payload)
Work == Origin \/ Read \/ Decide \/ Relay \/ Accept \/ Deliver
Next == Work \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)
HeadComplete == decision # "pending" => buffered >= 2
Consent == decision # "pending" => ((decision = "switch") = Eligible)
Exact == Done => output = (IF Eligible THEN <<3,4>> ELSE <<>>)
Completion == <>Done
=================================================================
