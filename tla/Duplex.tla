------------------------------- MODULE Duplex -------------------------------
EXTENDS Naturals
CONSTANTS Fault, Size, Window
VARIABLES sent, taken, reply, seen, stopped, content, outcome
vars == <<sent,taken,reply,seen,stopped,content,outcome>>
Init ==
    /\ sent = 0 /\ taken = 0 /\ reply = 0 /\ seen = 0
    /\ stopped = FALSE /\ content = "waiting" /\ outcome = "pending"
Done == outcome # "pending"
\* The request head commits to close. Queued units cannot be recalled.
Write ==
    /\ ~stopped /\ sent < Size /\ sent - taken < Window
    /\ sent' = sent+1
    /\ UNCHANGED <<taken,reply,seen,stopped,content,outcome>>
Read ==
    /\ taken < sent /\ reply # 413
    /\ taken' = taken+1
    /\ UNCHANGED <<sent,reply,seen,stopped,content,outcome>>
Respond ==
    /\ reply \in {0,103}
    /\ \/ /\ reply = 0 /\ reply' = 103
       \/ /\ taken > 0 /\ taken < Size /\ reply' = 413
       \/ /\ taken = Size /\ reply' = 200
    /\ UNCHANGED <<sent,taken,seen,stopped,content,outcome>>
Observe ==
    /\ reply # seen /\ (Fault # "serial" \/ sent = Size)
    /\ seen' = reply
    /\ stopped' = (stopped \/ (reply = 413 /\ Fault # "late")
                           \/ (reply = 103 /\ Fault = "hint"))
    /\ UNCHANGED <<sent,taken,reply,content,outcome>>
\* A peer may withhold the response content until the sender stops.
Supply ==
    /\ reply \in {200,413} /\ content = "waiting"
    /\ reply = 200 \/ stopped \/ sent = Size
    /\ content' \in (IF reply = 413 THEN {"complete","short"} ELSE {"complete"})
    /\ UNCHANGED <<sent,taken,reply,seen,stopped,outcome>>
Publish ==
    /\ seen \in {200,413} /\ content # "waiting"
    /\ outcome' = IF content = "complete" \/ Fault = "partial" THEN "reported" ELSE "failed"
    /\ UNCHANGED <<sent,taken,reply,seen,stopped,content>>
Work == ~Done /\ (Write \/ Read \/ Respond \/ Observe \/ Supply \/ Publish)
Next == Work \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)
Bounds == taken <= sent /\ sent <= Size /\ sent - taken <= Window
NoHintStop == stopped => seen = 413
Complete == outcome = "reported" => content = "complete"
Progress == <>Done
=============================================================================
