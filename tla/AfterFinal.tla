-------------------------- MODULE AfterFinal --------------------------
EXTENDS Naturals
CONSTANTS Size, Window, Fault
VARIABLES kind, close, sent, relayed, read, complete, seen, queued, outcome
vars == <<kind,close,sent,relayed,read,complete,seen,queued,outcome>>
\* Begin after the final response head. A stream has already received
\* permission to send. An empty final arrived instead of 100.
Init == /\ kind \in {"stream","empty"}
        /\ close \in BOOLEAN
        /\ sent = 0 /\ relayed = 0 /\ read = 0
        /\ complete = (kind = "empty") /\ seen = FALSE
        /\ queued = FALSE /\ outcome = "open"
MustSend == kind = "stream" \/ ~close
Send == /\ sent < Size /\ sent - relayed < Window /\ ~queued
        /\ MustSend /\ (kind = "stream" \/ seen)
        /\ ~(Fault = "suppress" /\ kind = "empty")
        /\ sent' = sent+1
        /\ UNCHANGED <<kind,close,relayed,read,complete,seen,queued,outcome>>
Relay == /\ relayed < sent /\ relayed - read < Window
         /\ relayed' = relayed+1
         /\ UNCHANGED <<kind,close,sent,read,complete,seen,queued,outcome>>
Drain == /\ read < relayed
         /\ ~(Fault = "wait" /\ kind = "empty" /\ ~queued)
         /\ read' = read+1
         /\ UNCHANGED <<kind,close,sent,relayed,complete,seen,queued,outcome>>
EndReply == /\ ~complete /\ (read = Size \/ Fault = "head")
            /\ complete' = TRUE
            /\ UNCHANGED <<kind,close,sent,relayed,read,seen,queued,outcome>>
See == /\ complete /\ ~seen /\ seen' = TRUE
       /\ UNCHANGED <<kind,close,sent,relayed,read,complete,queued,outcome>>
Queue == /\ seen /\ ~queued /\ (~close \/ Fault = "persist")
         /\ (sent = Size \/ Fault = "skip" \/ (close /\ Fault = "persist"))
         /\ queued' = TRUE
         /\ UNCHANGED <<kind,close,sent,relayed,read,complete,seen,outcome>>
Parse == /\ queued /\ (read = Size \/ Fault = "eager")
         /\ outcome' = "parsed"
         /\ UNCHANGED <<kind,close,sent,relayed,read,complete,seen,queued>>
Drop == /\ seen /\ close /\ outcome' = "closed"
        /\ UNCHANGED <<kind,close,sent,relayed,read,complete,seen,queued>>
Done == outcome # "open"
Work == ~Done /\ (Send \/ Relay \/ Drain \/ EndReply \/ See \/ Queue \/ Parse \/ Drop)
Next == Work \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)
Order == read <= relayed /\ relayed <= sent /\ sent <= Size
StreamEnd == kind = "stream" /\ complete => read = Size
Persistence == queued => ~close
Written == queued => sent = Size /\ seen
Consumed == outcome = "parsed" => read = Size
Progress == <>Done
=======================================================================
