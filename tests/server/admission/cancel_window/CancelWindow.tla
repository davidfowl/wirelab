--------------------------- MODULE CancelWindow ---------------------------
CONSTANT Fault
VARIABLES client, gate, reader, positive, waiter, sentInWindow
vars == <<client, gate, reader, positive, waiter, sentInWindow>>

\* One full slot already eligible at the 100-tick floor. One queued peer,
\* one pending read, one whole follow-up GET. No other reader or timeout.
Init == /\ client = "ready" /\ gate = "scan" /\ reader = "pending"
        /\ positive = FALSE /\ waiter = "queued" /\ sentInWindow = FALSE

\* Send starts the write. Neither arrival nor send completion is implied.
Send == /\ client = "ready" /\ client' = "sent"
        /\ sentInWindow' = (reader = "cancelled")
        /\ UNCHANGED <<gate, reader, positive, waiter>>
Arrive == /\ client = "sent"
          /\ client' = CASE reader = "shutdown" -> "late"
                          [] reader = "cancelled" -> "window"
                          [] gate = "scan" -> "before"
                          [] OTHER -> "racing"
          /\ UNCHANGED <<gate, reader, positive, waiter, sentInWindow>>

\* IdleSlots.Slot.Close samples Available before the stamp comparison.
\* A positive read can consume the bytes before Resume changes the stamp.
Readable == client \in {"before", "racing"} /\ reader = "pending"
Sample == /\ gate = "scan" /\ reader \in {"pending", "returned"}
          /\ gate' = IF Readable /\ Fault # "skip" THEN "defer" ELSE "empty"
          /\ UNCHANGED <<client, reader, positive, waiter, sentInWindow>>
Claim == /\ gate = "empty" /\ reader \in {"pending", "returned"}
         /\ gate' = "claimed"
         /\ UNCHANGED <<client, reader, positive, waiter, sentInWindow>>
Cancel == /\ gate = "claimed" /\ gate' = "cancel"
          /\ UNCHANGED <<client, reader, positive, waiter, sentInWindow>>

\* Wire.cs can observe a successful read even when cancellation was requested.
Read == /\ Readable /\ reader' = "returned" /\ positive' = TRUE
        /\ UNCHANGED <<client, gate, waiter, sentInWindow>>
Advance(fromState, toState) ==
    /\ reader = fromState /\ reader' = toState
    /\ UNCHANGED <<client, gate, positive, waiter, sentInWindow>>
Resume == Advance("returned", "active")
Respond == Advance("active", "replied")
ReadCancelled == /\ gate = "cancel"
                 /\ (Advance("pending", "cancelled")
                     \/ (Fault = "drop" /\ Advance("returned", "cancelled")))
Shutdown == /\ reader = "cancelled" /\ reader' = "shutdown"
            /\ UNCHANGED <<client, gate, positive, waiter, sentInWindow>>

\* No third request. Collapse the next eligible interval and uncontested
\* retirement after a successful reply. Assume eventual release in both
\* cases, followed by a complete response to the waiter.
RetireAgain == Advance("replied", "retired")
ServeWaiter == /\ reader \in {"shutdown", "retired"} /\ waiter = "queued"
               /\ waiter' = "served"
               /\ UNCHANGED <<client, gate, reader, positive, sentInWindow>>
Done == waiter = "served" /\ client \notin {"ready", "sent"}
Work == Send \/ Arrive \/ Sample \/ Claim \/ Cancel \/ Read \/ Resume
        \/ Respond \/ ReadCancelled \/ Shutdown \/ RetireAgain \/ ServeWaiter
Next == Work \/ (Done /\ UNCHANGED vars)
\* Each action advances a finite stage. Weak fairness excludes endless
\* stuttering with work enabled, including a send or delivery still due.
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)

PositiveSurvives == positive => reader \in {"returned", "active", "replied", "retired"}
ReadableSurvives == client = "before" => reader \notin {"cancelled", "shutdown"}
Progress == <>Done
Reply == (positive \/ client = "before") ~> (reader \in {"replied", "retired"})

\* Deliberately stronger than the policy. Require both the send and its
\* delivery to be inside the window, not merely before a client sees EOF.
WindowSurvives == ~(Done /\ sentInWindow /\ client = "window" /\ reader = "shutdown")
=============================================================================
