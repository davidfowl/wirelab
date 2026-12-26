--------------------------- MODULE FirstGet ---------------------------
CONSTANT DropReply
VARIABLES host, opened, sent, owner, phase, read, acceptedAtSend, readBeforeMarker
vars == <<host, opened, sent, owner, phase, read, acceptedAtSend, readBeforeMarker>>

Init == /\ host = "serving"
        /\ opened = "none" /\ sent = "none"
        /\ owner = "none" /\ phase = "head" /\ read = "waiting"
        /\ acceptedAtSend = FALSE /\ readBeforeMarker = FALSE

\* Only the server's gate closes admission. The supervisor can signal
\* earlier. A separate readiness GET is queued between A and B.
KeepExchange == UNCHANGED <<opened, sent, owner, phase, read, acceptedAtSend, readBeforeMarker>>
RequestStop == host = "serving" /\ host' = "requested" /\ KeepExchange
CloseGate == host = "requested" /\ host' = "draining" /\ KeepExchange
Exit == /\ owner # "A" \/ phase \in {"closed", "written"}
        /\ host = "draining" /\ host' = "gone" /\ KeepExchange
QueueMarker == host = "gone" /\ host' = "queued" /\ KeepExchange
StartB == host = "queued" /\ host' = "running" /\ KeepExchange
MarkerReply == host = "running" /\ host' = "ready" /\ KeepExchange

Connect == /\ owner = "none" /\ owner' = "queue" /\ opened' = host
           /\ UNCHANGED <<host, sent, phase, read, acceptedAtSend, readBeforeMarker>>
\* Completion at the client says nothing about a server read.
Send == /\ owner # "none" /\ sent = "none" /\ phase = "head"
        /\ sent' = host /\ acceptedAtSend' = (owner = "A")
        /\ UNCHANGED <<host, opened, owner, phase, read, readBeforeMarker>>

GateOpen == host \in {"serving", "requested"}
Accept == /\ owner = "queue"
          /\ \/ /\ GateOpen /\ owner' = "A"
             \/ /\ host \in {"running", "ready"} /\ owner' = "B"
          /\ UNCHANGED <<host, opened, sent, phase, read, acceptedAtSend, readBeforeMarker>>

KeepPeer == UNCHANGED <<host, opened, sent, owner, read, acceptedAtSend, readBeforeMarker>>
Admit == /\ sent # "none" /\ (owner = "B" \/ (owner = "A" /\ GateOpen))
         /\ phase = "head" /\ phase' = "admitted" /\ KeepPeer
Retire == /\ owner = "A" /\ host = "draining"
          /\ phase = "head" /\ phase' = "closed" /\ KeepPeer
Dispatch == phase = "admitted" /\ phase' = "ran" /\ KeepPeer
Write == phase = "ran" /\ phase' = "written" /\ KeepPeer
Discard == /\ DropReply /\ owner = "A" /\ host = "draining"
           /\ phase = "ran" /\ phase' = "closed" /\ KeepPeer

Read == /\ read = "waiting" /\ phase \in {"closed", "written"}
        /\ read' = IF phase = "closed" THEN "noReply" ELSE "reply"
        /\ readBeforeMarker' = (host \notin {"queued", "running", "ready"})
        /\ UNCHANGED <<host, opened, sent, owner, phase, acceptedAtSend>>

Done == read # "waiting" /\ host = "ready"
Work == RequestStop \/ CloseGate \/ Exit \/ QueueMarker \/ StartB \/ MarkerReply
        \/ Connect \/ Send \/ Accept \/ Admit \/ Retire \/ Dispatch \/ Write \/ Discard \/ Read
Next == Work \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)

Progress == <>Done
Drain == (phase = "admitted") ~> (read = "reply")
PreserveQueue == (owner = "queue" /\ host = "draining") ~> (owner = "B" /\ read = "reply")
Continuity == (Done /\ readBeforeMarker /\ opened = "requested" /\ sent = "requested")
              => read = "reply"
BeforeStop == (Done /\ readBeforeMarker /\ acceptedAtSend /\ sent = "serving")
              => read = "reply"
=======================================================================
