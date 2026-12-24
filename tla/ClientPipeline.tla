----------------------- MODULE ClientPipeline -----------------------
EXTENDS Naturals
CONSTANT Fault
VARIABLES closing, hints, sent, forwarded, produced, relayed, consumed, delivered, result
vars == <<closing,hints,sent,forwarded,produced,relayed,consumed,delivered,result>>
Batch == 3
Finals == IF closing > Batch THEN Batch ELSE closing
Width == IF hints THEN 2 ELSE 1
Limit == Finals * Width
Init == /\ closing \in 1..4 /\ hints \in BOOLEAN
        /\ (hints => closing = 4)
        /\ sent = 0 /\ forwarded = 0 /\ produced = 0 /\ relayed = 0
        /\ consumed = 0 /\ delivered = 0 /\ result = "pending"
Send == /\ sent < Batch /\ (Fault # "serial" \/ sent = delivered)
        /\ sent' = sent + 1
        /\ UNCHANGED <<closing,hints,forwarded,produced,relayed,consumed,delivered,result>>
Forward == /\ forwarded < sent /\ forwarded' = forwarded + 1
           /\ UNCHANGED <<closing,hints,sent,produced,relayed,consumed,delivered,result>>
\* The test origin deliberately waits for the complete batch.
Produce == /\ forwarded = Batch /\ produced < Limit /\ produced' = produced + 1
           /\ UNCHANGED <<closing,hints,sent,forwarded,relayed,consumed,delivered,result>>
Relay == /\ relayed < produced /\ relayed' = relayed + 1
         /\ UNCHANGED <<closing,hints,sent,forwarded,produced,consumed,delivered,result>>
Receive == /\ consumed < relayed /\ consumed' = consumed + 1
           /\ delivered' = IF Fault = "hint" THEN delivered + 1 ELSE consumed' \div Width
           /\ result' = IF consumed' < Limit
                         THEN IF Fault = "suffix" /\ consumed' < relayed /\ consumed' % Width = 0
                              THEN "retire" ELSE "pending"
                         ELSE IF closing < Batch /\ Fault # "short" THEN "short"
                         ELSE IF closing <= Batch THEN "retire" ELSE "idle"
           /\ UNCHANGED <<closing,hints,sent,forwarded,produced,relayed>>
Done == result # "pending"
Work == ~Done /\ (Send \/ Forward \/ Produce \/ Relay \/ Receive)
Next == Work \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)
Owner == delivered = consumed \div Width
Drained == Done => consumed = Limit
Reported == Done => ((result = "short") = (closing < Batch))
Idle == Done => ((result = "idle") = (closing > Batch))
Progress == <>Done
=====================================================================
