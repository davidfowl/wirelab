----------------------------- MODULE SourceEnd -----------------------------
EXTENDS Naturals
CONSTANTS Limit, Fault
VARIABLES blocks, offer, sent, writer, ending, received, result
vars == <<blocks,offer,sent,writer,ending,received,result>>
\* Begin after an accepted 100. The peer drains every data unit.
\* An over-limit input can race a 200 head or a whole 200 response.
Init == /\ blocks \in {Limit, Limit+1}
        /\ offer \in (IF blocks = Limit THEN {0} ELSE {0,1,2})
        /\ sent = 0 /\ writer = "reading" /\ ending = "open"
        /\ received = 0 /\ result = "pending"
Done == result # "pending"
Transfer ==
    /\ writer = "reading" /\ sent < blocks /\ sent < Limit
    /\ sent' = sent+1
    /\ UNCHANGED <<blocks,offer,writer,ending,received,result>>
ReadEnd ==
    /\ writer = "reading" /\ sent = Limit
    /\ writer' = IF sent = blocks THEN "complete" ELSE "failed"
    /\ ending' = IF sent = blocks \/ Fault = "zero" THEN "lastChunk"
                 ELSE IF Fault = "silent" THEN "open" ELSE "eof"
    /\ UNCHANGED <<blocks,offer,sent,received,result>>
\* The peer can leave the connection open after observing client EOF.
ReadReply ==
    /\ received < 2 /\ (received < offer \/ ending = "lastChunk")
    /\ received' = received+1
    /\ UNCHANGED <<blocks,offer,sent,writer,ending,result>>
Abort ==
    /\ writer = "failed"
    /\ received = 2 \/ Fault \notin {"silent","half"}
    /\ ending' = "eof" /\ result' = "failed"
    /\ UNCHANGED <<blocks,offer,sent,writer,received>>
Publish ==
    /\ received = 2 /\ (writer = "complete" \/ Fault = "early")
    /\ result' = "success"
    /\ UNCHANGED <<blocks,offer,sent,writer,ending,received>>
Work == ~Done /\ (Transfer \/ ReadEnd \/ ReadReply \/ Abort \/ Publish)
Next == Work \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)
Quota == sent <= Limit
Terminator == ending = "lastChunk" => writer = "complete" /\ sent = blocks
BothComplete == result = "success" => writer = "complete" /\ received = 2
Progress == <>Done
=============================================================================
