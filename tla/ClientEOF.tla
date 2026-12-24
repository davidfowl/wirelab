----------------------------- MODULE ClientEOF -----------------------------
EXTENDS Naturals
CONSTANT Fault
VARIABLES mode, cut, sent, read, ending, result, ready, second
vars == <<mode, cut, sent, read, ending, result, ready, second>>

\* An entire valid final head has arrived. Two bytes were intended. Only
\* the framed modes declare this length. A terminal read waits behind queued data.
Init == /\ mode \in {"persistent", "closing", "eof"} /\ cut \in 0..2
        /\ sent = 0 /\ read = 0 /\ ending = "open"
        /\ result = "pending" /\ ready = FALSE /\ second = "none"
Send == /\ sent < cut /\ sent' = sent + 1
        /\ UNCHANGED <<mode, cut, read, ending, result, ready, second>>
Finish == /\ ending = "open" /\ sent = cut /\ (cut < 2 \/ mode = "eof")
          /\ ending' \in {"fin", "error"}
          /\ UNCHANGED <<mode, cut, sent, read, result, ready, second>>
Consume == /\ read < sent /\ read' \in (read+1)..sent
           /\ UNCHANGED <<mode, cut, sent, ending, result, ready, second>>

\* The harness withholds FIN for a complete framed response, including
\* one with Connection: close. A reader waiting for FIN here will stall.
Decide == /\ (ending # "open" /\ (read = sent \/ Fault = "skip"))
             \/ (mode # "eof" /\ read = 2 /\ ~(Fault = "wait" /\ mode = "closing"))
          /\ result' = IF mode = "eof"
                       THEN IF ending = "fin" \/ Fault = "swallow" THEN "published" ELSE "failed"
                       ELSE IF read = 2 \/ Fault = "short" THEN "published" ELSE "failed"
          /\ ready' = ((mode = "persistent" /\ read = 2 /\ Fault # "retire")
                      \/ (Fault = "report" /\ read < 2))
          /\ UNCHANGED <<mode, cut, sent, read, ending, second>>
\* Observe a real second call separately from what the API reported.
Attempt == /\ result # "pending" /\ second = "none"
           /\ second' = IF (mode = "persistent" /\ read = 2)
                          \/ (Fault = "late" /\ result = "failed")
                        THEN "sent" ELSE "refused"
           /\ UNCHANGED <<mode, cut, sent, read, ending, result, ready>>
Work == (result = "pending" /\ (Send \/ Finish \/ Consume \/ Decide)) \/ Attempt
Done == second # "none"
Next == Work \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)

Drained == result # "pending" => read = cut
\* A read error cannot act as the missing delimiter, even after both
\* intended bytes. The length-framed modes never need a terminal read.
Complete == (mode = "eof" /\ ending = "fin") \/ (mode # "eof" /\ cut = 2)
Published == result # "pending" => ((result = "published") = Complete)
MaySend == mode = "persistent" /\ cut = 2
Reported == result # "pending" => ready = MaySend
OnWire == Done => ((second = "sent") = MaySend)
Progress == <>Done
=============================================================================
