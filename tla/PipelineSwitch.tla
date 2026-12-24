------------------------ MODULE PipelineSwitch ------------------------
EXTENDS Naturals
CONSTANT Fault
VARIABLES ending, relayed, delivered, sent, forwarded, answered, received, owner
vars == <<ending, relayed, delivered, sent, forwarded, answered, received, owner>>
\* Begin after enqueueing HEAD and GET. A short batch ends after HEAD.
Finals == IF ending = "short" THEN 1 ELSE 2
Init == /\ ending \in {"aligned", "surplus", "short", "closing", "switch-eof"}
        /\ relayed = 0 /\ delivered = 0 /\ sent = FALSE /\ forwarded = FALSE
        /\ answered = FALSE /\ received = FALSE /\ owner = "batch"
RelayFinal == /\ relayed < Finals /\ relayed' = relayed + 1
              /\ UNCHANGED <<ending,delivered,sent,forwarded,answered,received,owner>>
ReadFinal == /\ owner = "batch" /\ delivered < relayed
             /\ delivered' = delivered + 1
             /\ UNCHANGED <<ending,relayed,sent,forwarded,answered,received,owner>>
Decide == /\ owner = "batch" /\ delivered = Finals
          /\ owner' = IF ending = "short" \/ ending = "closing" \/
                       (ending = "surplus" /\ Fault # "extra") \/
                       (ending = "aligned" /\ Fault = "retire")
                      THEN "retired" ELSE "ready"
          /\ UNCHANGED <<ending,relayed,delivered,sent,forwarded,answered,received>>
Write == /\ owner = "ready" /\ sent' = TRUE /\ owner' = "waiting"
         /\ UNCHANGED <<ending,relayed,delivered,forwarded,answered,received>>
Forward == /\ sent /\ ~forwarded /\ forwarded' = TRUE
           /\ UNCHANGED <<ending,relayed,delivered,sent,answered,received,owner>>
\* The origin accepts or disconnects. The relay preserves that outcome.
Answer == /\ forwarded /\ ~answered /\ answered' = TRUE
          /\ UNCHANGED <<ending,relayed,delivered,sent,forwarded,received,owner>>
Receive == /\ answered /\ ~received /\ received' = TRUE
           /\ UNCHANGED <<ending,relayed,delivered,sent,forwarded,answered,owner>>
Transfer == /\ owner = "waiting" /\ received
            /\ owner' = IF ending = "switch-eof" /\ Fault # "early"
                         THEN "retired" ELSE "opaque"
            /\ UNCHANGED <<ending,relayed,delivered,sent,forwarded,answered,received>>
Done == owner \in {"retired", "opaque"}
Work == RelayFinal \/ ReadFinal \/ Decide \/ Write \/ Forward \/ Answer \/ Receive \/ Transfer
Next == Work \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)
Permission == sent => (delivered = 2 /\ ending \in {"aligned","switch-eof"})
Accepted == owner = "opaque" => (received /\ ending # "switch-eof")
Useful == (Done /\ ending = "aligned") => owner = "opaque"
Progress == <>Done
=======================================================================
