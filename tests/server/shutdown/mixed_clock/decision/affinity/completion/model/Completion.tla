-------------------------- MODULE Completion --------------------------
CONSTANT SkipDrain
VARIABLES writer, wait, inspection, disposedAt
producer == <<wait, inspection, disposedAt>>
vars == <<writer, producer>>

Init == /\ writer = "sending" /\ wait = "pending"
        /\ inspection = "none" /\ disposedAt = "none"

\* One successful fixed write. The writer holds gate from Lock to Unlock.
Check == /\ writer = "sending" /\ writer' = "checked" /\ UNCHANGED producer
Reset == /\ writer = "checked" /\ writer' = "reset" /\ UNCHANGED producer
Lock == /\ writer = "reset" /\ writer' = "locked" /\ UNCHANGED producer
Clear == /\ writer = "locked" /\ writer' = "clear" /\ UNCHANGED producer
Signal == /\ writer = "clear" /\ inspection = "drain"
          /\ writer' = "signalled" /\ inspection' = "woken"
          /\ UNCHANGED <<wait, disposedAt>>
Unlock == /\ writer = "signalled" \/ (writer = "clear" /\ inspection # "drain")
          /\ writer' = "unlocked" /\ UNCHANGED producer
Publish == /\ writer = "unlocked" /\ writer' = "published" /\ UNCHANGED producer
Report == /\ writer = "published" /\ writer' = "reported" /\ UNCHANGED producer

\* WaitAsync may stop waiting for the producer while its write continues.
Cancel == /\ wait = "pending" /\ writer \notin {"sending", "reported"}
          /\ wait' = "cancelled" /\ UNCHANGED <<writer, inspection, disposedAt>>
Normal == /\ wait = "pending" /\ writer = "reported"
          /\ wait' = "normal" /\ UNCHANGED <<writer, inspection, disposedAt>>

\* ProduceAsync takes gate to invalidate the writer. A pending waiter may
\* resume after Signal on a separate thread without acquiring gate again.
Inspect == /\ wait # "pending" /\ inspection = "none"
           /\ writer \notin {"locked", "clear", "signalled"}
           /\ inspection' = IF writer \in {"checked", "reset"} THEN "drain" ELSE "idle"
           /\ UNCHANGED <<writer, wait, disposedAt>>

Dispose == /\ disposedAt = "none" /\ inspection # "none"
           /\ inspection # "drain" \/ SkipDrain
           /\ disposedAt' = writer /\ UNCHANGED <<writer, wait, inspection>>

Step == Check \/ Reset \/ Lock \/ Clear \/ Signal \/ Unlock \/ Publish \/ Report
        \/ Cancel \/ Normal \/ Inspect \/ Dispose
Done == disposedAt # "none" /\ writer = "reported"
Next == Step \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Step)
Progress == <>Done

Lease == disposedAt = "none" \/ disposedAt \in {"signalled", "unlocked", "published", "reported"}
Ordered == wait = "normal" => writer = "reported" /\ disposedAt \in {"none", "reported"}

\* Require completed traces, including the final report, for each order.
NoLocked == ~(Done /\ disposedAt = "signalled")
NoPending == ~(Done /\ disposedAt = "unlocked" /\ inspection = "woken")
NoPublished == ~(Done /\ disposedAt = "published" /\ inspection = "woken")
=======================================================================
