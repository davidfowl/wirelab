-------------------------- MODULE Receive --------------------------
CONSTANT Fault
VARIABLES pc, data, stale, ready, leased
vars == <<pc, data, stale, ready, leased>>

\* One warm connection, no unread suffix, previous write complete.
\* The initial hint allows an immediate try even before any new report.
Init == /\ pc = "probe" /\ data = "absent" /\ stale = TRUE
        /\ ready \in BOOLEAN /\ leased = TRUE

Arrive == /\ data = "absent" /\ data' = "queued"
          /\ UNCHANGED <<pc, stale, ready, leased>>

\* Side.Report coalesces reports and schedules only a waiting reader.
Report == /\ pc # "done" /\ ready' = TRUE
          /\ pc' = IF pc = "sleep" THEN "probe" ELSE pc
          /\ UNCHANGED leased

Notify == /\ data = "queued" /\ data' = "reported"
          /\ Report /\ UNCHANGED stale
Stale == /\ stale /\ stale' = FALSE /\ Report /\ UNCHANGED data

\* Consume before Try. A later edge can arrive even during the receive.
Probe == /\ pc = "probe" /\ ready' = FALSE
         /\ pc' = IF ready THEN "receive" ELSE "return"
         /\ leased' = (leased \/ ready)
         /\ UNCHANGED <<data, stale>>

TryRead == /\ pc = "receive"
           /\ pc' = IF data = "absent" THEN "return" ELSE "done"
           /\ UNCHANGED <<data, stale, ready, leased>>

\* Both no signal and WouldBlock reach this point.
Release == /\ pc = "return" /\ pc' = "arm"
           /\ leased' = (Fault = "retain" /\ leased)
           /\ UNCHANGED <<data, stale, ready>>

\* Side.Wait can install Waiting only from Idle. An earlier report
\* forces a retry. The broken version overwrites that report.
Arm == /\ pc = "arm"
       /\ ready' = (ready /\ Fault # "drop")
       /\ pc' = IF ready' THEN "probe" ELSE "sleep"
       /\ UNCHANGED <<data, stale, leased>>

Reader == Probe \/ TryRead \/ Release \/ Arm
Next == Reader \/ Arrive \/ Notify \/ Stale
        \/ (pc \in {"sleep", "done"} /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Reader) /\ WF_vars(Notify)
Returned == pc \in {"arm", "sleep"} => ~leased
Owned == pc \in {"receive", "done"} => leased
Progress == (data # "absent") ~> (pc = "done")
=====================================================================
