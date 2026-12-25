------------------------ MODULE ReadPublication ------------------------
EXTENDS Naturals
CONSTANT Fault
VARIABLES cut, phase, cancelAt, touched, result, complete, drained, sent, successor
vars == <<cut, phase, cancelAt, touched, result, complete, drained, sent, successor>>

\* The transport has returned. One streaming read still needs authority to
\* publish either the last data bytes or the validated end of the trailers.
Init == /\ cut \in {"fixed", "chunk", "trailers"}
        /\ phase = "ready" /\ cancelAt = "none"
        /\ touched = FALSE /\ result = "pending" /\ complete = FALSE /\ drained = FALSE
        /\ sent = FALSE /\ successor = FALSE

\* One cancellation is possible until the handler returns. It may fire
\* from the destination's GetSpan while the library is obtaining the span.
Cancel == /\ cancelAt = "none" /\ phase \in {"ready", "granted", "access", "read"}
          /\ cancelAt' = phase
          /\ UNCHANGED <<cut,phase,touched,result,complete,drained,sent,successor>>

Sample == /\ phase = "ready"
          /\ IF cancelAt = "none" \/ Fault = "late"
                THEN phase' = "granted" /\ result' = "pending"
                ELSE phase' = "read" /\ result' = "denied"
          /\ UNCHANGED <<cut,cancelAt,touched,complete,drained,sent,successor>>
Access == /\ phase = "granted" /\ cut # "trailers"
          /\ phase' = "access" /\ touched' = TRUE
          /\ UNCHANGED <<cut,cancelAt,result,complete,drained,sent,successor>>

\* The last chunk's data still leaves the CRLF, zero chunk and trailers.
Publish == /\ phase = "access" \/ (phase = "granted" /\ cut = "trailers")
           /\ phase' = "read"
           /\ IF Fault = "revoke" /\ cancelAt = "access"
                 THEN result' = "denied" /\ complete' = FALSE
                 ELSE result' = (IF cut = "trailers" THEN "end" ELSE "data")
                      /\ complete' = (cut # "chunk" \/ Fault = "chunkEnd")
           /\ UNCHANGED <<cut,cancelAt,touched,drained,sent,successor>>

\* The positive chunk control checks the incomplete result before it
\* drains framing. Cancellation prevents starting a new read.
Drain == /\ phase = "read" /\ cut = "chunk" /\ ~drained /\ cancelAt = "none"
         /\ drained' = TRUE /\ complete' = TRUE
         /\ UNCHANGED <<cut,phase,cancelAt,touched,result,sent,successor>>

\* Even a handler that caught cancellation attempts a successful response.
\* There is one queued successor on this otherwise persistent connection.
Return == /\ phase = "read" /\ phase' = "returned"
          /\ cut # "chunk" \/ drained \/ cancelAt # "none"
          /\ sent' = (cancelAt = "none" \/ Fault = "reply")
          /\ UNCHANGED <<cut,cancelAt,touched,result,complete,drained,successor>>
Dispatch == /\ phase = "returned" /\ phase' = "done"
            /\ successor' = (complete /\ (sent \/ Fault = "reuse"))
            /\ UNCHANGED <<cut,cancelAt,touched,result,complete,drained,sent>>

Done == phase = "done"
Work == Sample \/ Access \/ Publish \/ Drain \/ Return \/ Dispatch
Next == Cancel \/ Work \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)

Authorization == cancelAt = "ready" => ~touched /\ result \in {"pending", "denied"}
StableGrant == phase \in {"read", "returned", "done"} /\ cancelAt # "ready" =>
               /\ result = (IF cut = "trailers" THEN "end" ELSE "data")
               /\ touched = (cut # "trailers")
Boundary == complete = (drained \/ result = "end" \/ (cut = "fixed" /\ result = "data"))
Response == phase \in {"returned", "done"} => sent = (cancelAt = "none")
Reuse == Done => successor = (cancelAt = "none" /\ complete)
Progress == <>Done
=========================================================================
