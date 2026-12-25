--------------------------- MODULE LiveResponses ---------------------------
EXTENDS Naturals

\* Two admitted chunked replies, one unit of buffer space per connection.
\* The slow peer already consumed its first event and stopped reading.
\* Its next write filled the buffer. No fairness assumption can empty it.
CONSTANTS Events, Lifetime, Grace, Fault
VARIABLES now, stopAt, fast, slow, count, lastAt, reused
vars == <<now, stopAt, fast, slow, count, lastAt, reused>>
Never == Lifetime + 1
Init == /\ now = 0 /\ stopAt = Never
        /\ fast = "open" /\ slow = "full" /\ count = 0
        /\ lastAt = Never /\ reused = FALSE

Open == now < Lifetime /\ now < stopAt + Grace
Stop == /\ stopAt = Never /\ now < Lifetime
        /\ stopAt' = now
        /\ UNCHANGED <<now, fast, slow, count, lastAt, reused>>
Tick == /\ Open /\ now' = now + 1
        /\ UNCHANGED <<stopAt, fast, slow, count, lastAt, reused>>

\* Producer and reader move separately. Stop can end the producer early.
Send == /\ Open /\ stopAt = Never /\ fast = "open" /\ count < Events
        /\ fast' = "full" /\ count' = count + 1
        /\ UNCHANGED <<now, stopAt, slow, lastAt, reused>>
Read == /\ fast = "full" /\ fast' = "open"
        /\ UNCHANGED <<now, stopAt, slow, count, lastAt, reused>>
Last == /\ Open /\ fast = "open" /\ (count = Events \/ stopAt # Never)
        /\ fast' = "last" /\ lastAt' = now
        /\ UNCHANGED <<now, stopAt, slow, count, reused>>

\* A last chunk already written may be read after expiry. The reader can
\* then complete a follow-up POST and close, provided stop has not begun.
Finish == /\ (fast = "last" \/ (Fault = "earlyReuse" /\ fast = "open"))
          /\ fast' = "released" /\ reused' = (stopAt = Never)
          /\ UNCHANGED <<now, stopAt, slow, count, lastAt>>
CancelFast == /\ ~Open /\ fast \in {"open", "full"} /\ fast' = "aborted"
              /\ UNCHANGED <<now, stopAt, slow, count, lastAt, reused>>
CancelSlow == /\ ~Open /\ slow = "full"
              /\ slow' = IF Fault = "falseLast" THEN "last" ELSE "aborted"
              /\ UNCHANGED <<now, stopAt, fast, count, lastAt, reused>>

Done == fast \in {"released", "aborted"} /\ slow = "aborted"
Next == Stop \/ Tick \/ Send \/ Read \/ Last \/ Finish \/ CancelFast \/ CancelSlow
        \/ (Done /\ UNCHANGED vars)

\* Fair scheduling of time, terminal consumption and cleanup only. Neither
\* successful writing nor reading an event before the deadline is assured.
Spec == /\ Init /\ [][Next]_vars
        /\ WF_vars(Tick) /\ WF_vars(Finish)
        /\ WF_vars(CancelFast) /\ WF_vars(CancelSlow)

\* RFC 9112 §§7.1, 8 and 9.3. A cancelled stream cannot acquire a last
\* chunk. Only a completed message permits reuse. Tick limits are local.
NoFalseLast == slow # "last" /\ (fast = "aborted" => lastAt = Never)
OnTime == lastAt # Never => lastAt < Lifetime /\ lastAt < stopAt + Grace
SafeReuse == reused => lastAt # Never /\ count = Events /\ fast = "released"
Release == <>Done
=============================================================================
