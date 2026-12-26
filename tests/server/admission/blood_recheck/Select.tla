------------------------------- MODULE Select -------------------------------
EXTENDS Naturals
CONSTANT Recheck
VARIABLES pc, at, bytes, received, outcome, waiter
vars == <<pc, at, bytes, received, outcome, waiter>>

\* One full, age-eligible Blood slot after poll, one persistent listener
\* waiter. No competing reader, EOF, stop, deadline expiry or I/O error.
\* should_give_up succeeds if entered. Arrival is socket readability, not
\* a client send. There is at most one arrival before disposition.
Init == /\ pc = "first" /\ at = "none" /\ bytes = 0 /\ received = 0
        /\ outcome = "pending" /\ waiter = "queued"

Arrive == /\ at = "none" /\ pc \in {"first", "selecting", "selected", "sampled"}
          /\ at' = pc /\ bytes' \in {1, 37}
          /\ UNCHANGED <<pc, received, outcome, waiter>>

\* A positive recv consumes the queued prefix into rx. A zero here models
\* WouldBlock, never a successful zero-byte receive (EOF).
First == /\ pc = "first" /\ received' = bytes
         /\ pc' = IF bytes = 0 THEN "selecting" ELSE "sampled"
         /\ UNCHANGED <<at, bytes, outcome, waiter>>
Choose == /\ pc = "selecting" /\ pc' = "selected"
          /\ UNCHANGED <<at, bytes, received, outcome, waiter>>
FinalRead == /\ pc = "selected" /\ Recheck
             /\ pc' = "sampled" /\ received' = bytes
             /\ UNCHANGED <<at, bytes, outcome, waiter>>
Omit == /\ pc = "selected" /\ ~Recheck /\ pc' = "sampled"
        /\ UNCHANGED <<at, bytes, received, outcome, waiter>>

Dispose == /\ pc = "sampled" /\ pc' = "decided"
           /\ outcome' = IF received > 0 THEN "request" ELSE "expired"
           /\ UNCHANGED <<at, bytes, received, waiter>>

\* On Request assume the suffix, if needed, arrives and the reply succeeds.
\* The old client then closes or yields a later idle turn. No third request.
Reply == /\ pc = "decided" /\ outcome = "request" /\ outcome' = "replied"
         /\ UNCHANGED <<pc, at, bytes, received, waiter>>
Release == /\ pc = "decided" /\ outcome \in {"expired", "replied"}
           /\ pc' = "free" /\ UNCHANGED <<at, bytes, received, outcome, waiter>>
Admit == /\ pc = "free" /\ waiter = "queued" /\ waiter' = "served"
         /\ UNCHANGED <<pc, at, bytes, received, outcome>>

Work == Arrive \/ First \/ Choose \/ FinalRead \/ Omit \/ Dispose \/ Reply \/ Release \/ Admit
Done == waiter = "served"
Next == Work \/ (Done /\ UNCHANGED vars)
\* Every nonterminal action advances a bounded stage or consumes the sole
\* arrival. Weak fairness of their union rules out only infinite idling.
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)

Protected == at \in {"first", "selecting", "selected"}
Preserved == Protected => outcome # "expired"
Exact == received > 0 => received = bytes /\ outcome # "expired"
Progress == <>Done
Answered == Protected ~> (outcome = "replied")

\* Negative control. A new byte between the last WouldBlock and disposition
\* is outside the guarantee even with the extra receive.
ThroughDisposition == at = "sampled" => outcome # "expired"
=============================================================================
