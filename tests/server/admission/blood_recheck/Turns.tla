------------------------------- MODULE Turns -------------------------------
EXTENDS Naturals
CONSTANTS Limit, Debit, EarlyClose
VARIABLES pc, remaining, waiter
vars == <<pc, remaining, waiter>>

\* One slot with its first reply complete. The same waiter stays queued.
\* The peer may submit another prefix at every eligible selection.
Init == /\ pc = "idle" /\ remaining = Limit - 1 /\ waiter = "queued"

Select == /\ pc = "idle" /\ pc' = "selected"
          /\ UNCHANGED <<remaining, waiter>>

\* Abstract the two final receive results from Select.tla. If the worker
\* received bytes, assume any suffix arrives and application output succeeds.
Empty == /\ pc = "selected" /\ pc' = "closing"
         /\ UNCHANGED <<remaining, waiter>>
Positive == /\ pc = "selected" /\ pc' = "reading"
            /\ UNCHANGED <<remaining, waiter>>
Complete == /\ pc = "reading" /\ pc' = "writing"
            /\ UNCHANGED <<remaining, waiter>>
Reply == /\ pc = "writing"
         /\ remaining' = IF remaining > Debit THEN remaining - Debit ELSE 0
         /\ pc' = IF EarlyClose \/ remaining = 1 THEN "closing" ELSE "idle"
         /\ UNCHANGED waiter
Release == /\ pc = "closing" /\ pc' = "free"
           /\ UNCHANGED <<remaining, waiter>>
Admit == /\ pc = "free" /\ waiter = "queued"
         /\ waiter' = "served" /\ UNCHANGED <<pc, remaining>>

Work == Select \/ Empty \/ Positive \/ Complete \/ Reply \/ Release \/ Admit
Next == Work \/ (waiter = "served" /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)

Quota == remaining < Limit /\ (remaining = 0 => pc \in {"closing", "free"})
\* Only the reply transition is constrained. An empty receive may retire
\* the slot with requests left. Compare the destination with the new count.
ExactReply == [][(pc = "writing" /\ pc' # pc) =>
                pc' = (IF remaining' = 0 THEN "closing" ELSE "idle")]_vars
\* Check all steps so selection and release cannot silently spend a request.
Accounting == [][remaining' = (IF pc = "writing" /\ pc' # pc
                                THEN remaining - 1 ELSE remaining)]_vars
Progress == <>(waiter = "served")
=============================================================================
