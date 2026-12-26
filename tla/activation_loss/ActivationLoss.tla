------------------------ MODULE ActivationLoss ------------------------
EXTENDS Naturals, FiniteSets
CONSTANTS Standby, BlockTransfer
VARIABLES refs, post, stopped, exited, route, peer
vars == <<refs, post, stopped, exited, route, peer>>
Original == {"early", "gap"}
Clients == Original \cup {"fresh"}
Settled == \A c \in Original : peer[c] \in {"reset", "B"}

\* A granted 100 Continue on its only active slot. refs tracks just the
\* original listening socket, never the accepted POST or a rebound socket.
Init == /\ refs = IF Standby THEN {"A", "primary", "standby"} ELSE {"A", "primary"}
        /\ post = "granted" /\ stopped = FALSE /\ exited = FALSE
        /\ route = "pending" /\ peer = [c \in Clients |-> "absent"]

Connect(c) ==
    /\ peer[c] = "absent"
    /\ CASE c = "early" -> ~stopped
         [] c = "gap" -> exited /\ "primary" \in refs
         [] c = "fresh" -> Settled /\ route # "pending"
    /\ peer' = [peer EXCEPT ![c] = "queued"]
    /\ UNCHANGED <<refs, post, stopped, exited, route>>

Stop == /\ ~stopped /\ peer["early"] = "queued" /\ stopped' = TRUE
        /\ UNCHANGED <<refs, post, exited, route, peer>>
ReleaseA == /\ stopped /\ "A" \in refs /\ refs' = refs \ {"A"}
            /\ UNCHANGED <<post, stopped, exited, route, peer>>
Drain == /\ stopped /\ post # "replied"
         /\ post' = IF post = "granted" THEN "body" ELSE "replied"
         /\ UNCHANGED <<refs, stopped, exited, route, peer>>
ExitA == /\ ~exited /\ post = "replied" /\ "A" \notin refs /\ exited' = TRUE
         /\ UNCHANGED <<refs, post, stopped, route, peer>>

\* Last close destroys the original listen queue. Each peer observes
\* its loss separately, before the same address can be used for the probe.
Crash == /\ "primary" \in refs /\ peer["gap"] = "queued"
         /\ refs' = refs \ {"primary"}
         /\ peer' = IF refs' = {} THEN [c \in Clients |-> IF peer[c] = "queued" THEN "lost" ELSE peer[c]]
                                ELSE peer
         /\ UNCHANGED <<post, stopped, exited, route>>
StartB == /\ route = "pending" /\ "primary" \notin refs
          /\ IF refs = {}
                THEN /\ Settled /\ route' = "rebound" /\ refs' = {}
                ELSE /\ ~BlockTransfer /\ route' = "inherited" /\ refs' = refs \cup {"B"}
          /\ UNCHANGED <<post, stopped, exited, peer>>

\* One slot. A completed write frees it even when its client has not
\* yet read the reply. No client reconnects and no response is replayed.
Active == {c \in Clients : peer[c] = "active"}
Serve(c) == /\ route # "pending"
            /\ peer[c] = "active" \/ (peer[c] = "queued" /\ Active = {})
            /\ peer' = [peer EXCEPT ![c] = IF @ = "queued" THEN "active" ELSE "written"]
            /\ UNCHANGED <<refs, post, stopped, exited, route>>
Observe(c) == /\ peer[c] \in {"lost", "written"}
              /\ peer' = [peer EXCEPT ![c] = IF @ = "lost" THEN "reset" ELSE "B"]
              /\ UNCHANGED <<refs, post, stopped, exited, route>>

Work == Stop \/ ReleaseA \/ Drain \/ ExitA \/ Crash \/ StartB
        \/ (\E c \in Clients : Connect(c) \/ Serve(c) \/ Observe(c))
Healthy == peer["fresh"] = "B"
Next == Work \/ (Healthy /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)

OneSlot == Cardinality(Active) <= 1
Preserved == Healthy => (\A c \in Original : peer[c] = "B")
Outcome == Healthy => /\ exited /\ post = "replied"
                      /\ route = IF Standby THEN "inherited" ELSE "rebound"
                      /\ \A c \in Original : peer[c] = IF Standby THEN "B" ELSE "reset"
Progress == <>Healthy
=======================================================================
