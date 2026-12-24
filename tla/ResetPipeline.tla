-------------------------- MODULE ResetPipeline --------------------------
EXTENDS Naturals
CONSTANT Fault

\* The client has sent all requests on this pipeline. Start just
\* after the client has decoded the 205 head. The following GET is queued.
\* width counts framing bytes only. The next token stands for a complete
\* successful GET response. The proxy forwards the ordered stream unchanged.
VARIABLES width, sent, closed, relayed, eof, read, published, done
vars == <<width, sent, closed, relayed, eof, read, published, done>>
Init == /\ width \in {0, 5} /\ sent = 0 /\ relayed = 0 /\ read = 0
        /\ closed = FALSE /\ eof = FALSE /\ published = FALSE /\ done = "pending"
Send == /\ ~closed /\ sent <= width /\ sent' = sent + 1
        /\ UNCHANGED <<width, closed, relayed, eof, read, published, done>>
Cut == /\ ~closed /\ sent < width /\ closed' = TRUE
       /\ UNCHANGED <<width, sent, relayed, eof, read, published, done>>
Relay == /\ relayed < sent
         /\ (Fault # "stall" \/ relayed + 1 # width \/ published)
         /\ relayed' = relayed + 1
         /\ UNCHANGED <<width, sent, closed, eof, read, published, done>>
End == /\ closed /\ sent = relayed /\ ~eof /\ eof' = TRUE
       /\ UNCHANGED <<width, sent, closed, relayed, read, published, done>>
Drain == /\ read < relayed /\ read < width /\ read' = read + 1
         /\ UNCHANGED <<width, sent, closed, relayed, eof, published, done>>
Publish == /\ done = "pending" /\ ~published
           /\ (read = width \/ Fault = "skip" \/ (Fault = "lastChunk" /\ read = 3))
           /\ published' = TRUE
           /\ UNCHANGED <<width, sent, closed, relayed, eof, read, done>>
Reject == /\ done = "pending" /\ eof /\ read = relayed /\ read < width /\ done' = "rejected"
          /\ UNCHANGED <<width, sent, closed, relayed, eof, read, published>>
NextReply == /\ published /\ read = width /\ relayed > width /\ done' = "success"
             /\ UNCHANGED <<width, sent, closed, relayed, eof, read, published>>
Finished == done # "pending"
Work == Send \/ Cut \/ Relay \/ End \/ Drain \/ Publish \/ Reject \/ NextReply
Next == Work \/ (Finished /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)
Ordered == read <= relayed /\ relayed <= sent /\ sent <= width + 1
Outcome == /\ (done = "success" => ~closed /\ published /\ read = width)
           /\ (done = "rejected" => eof /\ sent < width)
CompleteBeforePublish == published => read = width
Completion == <>Finished
=============================================================================
