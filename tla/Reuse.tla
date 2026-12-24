--------------------------- MODULE Reuse ---------------------------
EXTENDS Naturals
CONSTANT Fault
VARIABLES limit, closing, produced, sent, consumed, final, received, action, parsed
vars == <<limit,closing,produced,sent,consumed,final,received,action,parsed>>
\* The origin has emitted a 200 head. 1 = data, 2 = zero chunk,
\* 3 = trailer line, 4 = empty line. The reply has no trailers.
Init == /\ limit \in 0..4 /\ closing \in BOOLEAN
        /\ produced = 0 /\ sent = 0 /\ consumed = 0
        /\ final = FALSE /\ received = 0 /\ action = "pending" /\ parsed = FALSE
Client == /\ produced < limit /\ produced' = produced+1
          /\ UNCHANGED <<limit,closing,sent,consumed,final,received,action,parsed>>
Forward == /\ sent < produced /\ action = "pending" /\ sent' = sent+1
           /\ UNCHANGED <<limit,closing,produced,consumed,final,received,action,parsed>>
Read == /\ consumed < sent /\ consumed' = consumed+1
        /\ UNCHANGED <<limit,closing,produced,sent,final,received,action,parsed>>
Finish == /\ ~final /\ consumed = (IF Fault = "zero" THEN 2 ELSE 4)
          /\ final' = TRUE
          /\ UNCHANGED <<limit,closing,produced,sent,consumed,received,action,parsed>>
Receive == /\ received < (IF final THEN 2 ELSE IF consumed > 0 THEN 1 ELSE 0)
           /\ received' = received+1
           /\ UNCHANGED <<limit,closing,produced,sent,consumed,final,action,parsed>>
Truncated == sent = limit /\ limit < 4
Choose == /\ action = "pending"
          /\ \/ received = 2
             \/ (Truncated /\ consumed = sent /\ received = (IF sent = 0 THEN 0 ELSE 1))
             \/ (Fault = "data" /\ received = 1)
          /\ action' = IF (closing /\ Fault # "close") \/ Truncated THEN "drop" ELSE "reuse"
          /\ UNCHANGED <<limit,closing,produced,sent,consumed,final,received,parsed>>
Parse == /\ action = "reuse" /\ ~parsed /\ consumed = 4
         /\ parsed' = TRUE
         /\ UNCHANGED <<limit,closing,produced,sent,consumed,final,received,action>>
Done == parsed \/ action = "drop"
Work == Client \/ Forward \/ Read \/ Finish \/ Receive \/ Choose \/ Parse
Next == Work \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)
Complete == final => consumed = 4
Boundary == action = "reuse" => sent = 4 /\ received = 2
Persistence == action = "reuse" => ~closing
Completion == <>Done
====================================================================
