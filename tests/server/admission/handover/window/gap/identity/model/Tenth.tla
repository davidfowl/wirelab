------------------------------- MODULE Tenth -------------------------------
\* One successful exchange, one old occupant, one replacement. Observing
\* a syscall return may lag the effect observed at the other end of TCP.
CONSTANT DropSendGuard
VARIABLE seen
Init == seen = {}
Step(event, needs) == /\ event \notin seen
                      /\ needs \subseteq seen
                      /\ seen' = seen \cup {event}

Start         == Step("Start", {})
ConnectReturn == Step("ConnectReturn", {"Start"})
BeginSend     == Step("BeginSend", {"ConnectReturn"})
SendReturn    == Step("SendReturn", {"BeginSend"})
Verify        == Step("Verify", {"SendReturn", "Write"})

OldLeave == Step("OldLeave", {"Start"})
Accept   == Step("Accept", {"OldLeave"})
Admit    == Step("Admit", IF DropSendGuard THEN {"Accept"} ELSE {"Accept", "BeginSend"})
Write    == Step("Write", {"Admit"})
LogReply == Step("LogReply", {"Write"})
Leave    == Step("Leave", {"LogReply"})

Done == {"Verify", "Leave"} \subseteq seen
Work == Start \/ ConnectReturn \/ BeginSend \/ SendReturn \/ Verify
        \/ OldLeave \/ Accept \/ Admit \/ Write \/ LogReply \/ Leave
Next == Work \/ (Done /\ UNCHANGED seen)
\* Each action fires at most once. Weak fairness excludes permanent
\* stuttering before completion, without placing any bound on delay.
Spec == Init /\ [][Next]_seen /\ WF_seen(Work)
Progress == <>Done
NoOverlap == "Accept" \in seen => "OldLeave" \in seen
ConnectedBeforeAdmit == "Admit" \in seen => "ConnectReturn" \in seen
SendingBeforeAdmit == "Admit" \in seen => "BeginSend" \in seen

\* Deliberately stronger orders, falsified even with the guard.
ConnectedBeforeAccept == "Accept" \in seen => "ConnectReturn" \in seen
SentBeforeAdmit == "Admit" \in seen => "SendReturn" \in seen
LoggedBeforeVerify == "Verify" \in seen => "LogReply" \in seen
=============================================================================
