------------------------- MODULE Activation -------------------------
EXTENDS Naturals, Sequences
CONSTANT Fault
VARIABLES old, hold, copies, listening, stopped, post, peer, admissions
plan == <<old, hold>>
vars == <<old, hold, copies, listening, stopped, post, peer, admissions>>
Replacement == IF old = "A" THEN "B" ELSE "A"

\* One slot in each generation. The old one has already sent 100 Continue.
\* The GET may already be queued, arrive during stop, or arrive after start.
Init == /\ old \in {"A", "B"} /\ hold \in BOOLEAN
        /\ copies = {"host", old} /\ listening = TRUE /\ stopped = FALSE
        /\ post = "granted" /\ peer \in {"absent", "queued"} /\ admissions = <<>>

Queue == /\ peer = "absent" /\ listening
         /\ peer' = "queued"
         /\ UNCHANGED <<plan,copies,listening,stopped,post,admissions>>
Stop == /\ ~stopped /\ stopped' = TRUE
        /\ UNCHANGED <<plan,copies,listening,post,peer,admissions>>

\* Releasing this descriptor leaves both the shared listening socket
\* and the old process's separate connected POST socket intact.
Release == /\ stopped /\ old \in copies
           /\ copies' = copies \ {old}
           /\ listening' = (Fault # "shutdown")
           /\ peer' = IF Fault = "drop" /\ peer = "queued" THEN "reset" ELSE peer
           /\ post' = IF Fault = "abort" /\ post # "replied" THEN "reset" ELSE post
           /\ UNCHANGED <<plan,stopped,admissions>>

\* The host can pass its copy before or after the old copy is released.
Start == /\ stopped /\ "host" \in copies /\ Replacement \notin copies
         /\ Fault # "serial" \/ post = "replied"
         /\ copies' = copies \cup {Replacement}
         /\ UNCHANGED <<plan,listening,stopped,post,peer,admissions>>

\* Record each delivery to an application, including a repeated dispatch.
Admit(g) == /\ g \in copies /\ listening
            /\ IF g = old THEN post = "replied" /\ (~stopped \/ Fault = "late")
                          ELSE TRUE
            /\ peer = "queued" \/ (Fault = "twice" /\ peer = "active" /\ Len(admissions) = 1)
            /\ admissions' = Append(admissions, g) /\ peer' = "active"
            /\ UNCHANGED <<plan,copies,listening,stopped,post>>
ReplyGet == /\ peer = "active" /\ peer' = "replied"
            /\ UNCHANGED <<plan,copies,listening,stopped,post,admissions>>

\* In the overlap schedule the client waits for a GET outcome before
\* sending its POST body. Dispatch of this admitted POST is still legal.
PeerDone == peer \in {"replied", "reset"}
SendBody == /\ stopped /\ post = "granted" /\ (~hold \/ PeerDone)
            /\ post' = "active"
            /\ UNCHANGED <<plan,copies,listening,stopped,peer,admissions>>
ReplyPost == /\ post = "active" /\ post' = "replied"
             /\ UNCHANGED <<plan,copies,listening,stopped,peer,admissions>>

Done == PeerDone /\ post = "replied" /\ copies = {"host", Replacement}
Work == Queue \/ Stop \/ Release \/ Start \/ Admit(old) \/ Admit(Replacement)
        \/ ReplyGet \/ SendBody \/ ReplyPost
Next == Work \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)

SharedSocket == listening /\ "host" \in copies
PreserveQueue == peer # "reset"
KeepGranted == post # "reset"
NoLate == \A i \in 1..Len(admissions) : admissions[i] = Replacement
Once == Len(admissions) <= 1 /\ (peer = "replied" => Len(admissions) = 1)
Progress == <>Done
=====================================================================
