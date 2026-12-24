------------------------- MODULE RequestEnd -------------------------
EXTENDS Naturals
CONSTANT Fault
VARIABLES last, stop, closing, limit, produced, sent, consumed, result
vars == <<last, stop, closing, limit, produced, sent, consumed, result>>

\* Start after the head (and any 100). 1 is the first payload byte.
\* 2 finishes the payload. For chunks, 3 is the zero chunk, 4 the
\* trailer and 5 the final empty line. A stopping handler reads one byte.
Init == /\ last \in {2,5} /\ stop \in BOOLEAN /\ closing \in BOOLEAN
        /\ limit \in 1..last /\ (stop => limit = 1)
        /\ produced = 0 /\ sent = 0 /\ consumed = 0 /\ result = "pending"
Client == /\ produced < limit /\ produced' = produced + 1
          /\ UNCHANGED <<last,stop,closing,limit,sent,consumed,result>>
Proxy == /\ sent < produced /\ sent' = sent + 1
         /\ UNCHANGED <<last,stop,closing,limit,produced,consumed,result>>
Read == /\ consumed < sent /\ consumed' = consumed + 1
        /\ UNCHANGED <<last,stop,closing,limit,produced,sent,result>>
Early == stop /\ consumed = 1
Complete == consumed = last
\* A client waiting on the early response keeps its send direction open.
EOF == ~stop /\ consumed = limit /\ limit < last
Publish == /\ (Early /\ Fault # "wait") \/ Complete \/ EOF
              \/ (Fault = "zero" /\ last = 5 /\ consumed = 3)
           /\ result' = IF Fault = "zero" /\ last = 5 /\ consumed = 3 THEN "reuse"
                         ELSE IF EOF THEN "reject"
                         ELSE IF closing \/ (Early /\ Fault # "partial") \/ Fault = "always"
                              THEN "close" ELSE "reuse"
           /\ UNCHANGED <<last,stop,closing,limit,produced,sent,consumed>>
Done == result # "pending"
Work == ~Done /\ (Client \/ Proxy \/ Read \/ Publish)
Next == Work \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)
Boundary == result = "reuse" => Complete /\ ~closing
Truncation == result = "reject" => EOF
Useful == Done /\ Complete /\ ~closing => result = "reuse"
Progress == <>Done
=====================================================================
