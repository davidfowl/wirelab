------------------------------- MODULE Token -------------------------------
EXTENDS Naturals
CONSTANTS Fault, Focus
VARIABLES same, elapsed, phase, leased, host, timer, saved, outcome, count
vars == <<same, elapsed, phase, leased, host, timer, saved, outcome, count>>

\* #168. One committed non-duplex producer, one pending write. The
\* response token is live at the filter. Treat the filter and elapsed
\* sample as one observation. No prior cancellation or transport failure.
\* Units are 100 ns TimeSpan ticks. The timer callback can lag the clock.
Limit == 1500000
Init == /\ same \in BOOLEAN /\ elapsed \in {1499999, 1500000, 1500001}
        /\ phase = "filter" /\ leased = TRUE /\ host = FALSE /\ timer = FALSE
        /\ saved = "none" /\ outcome = "none" /\ count = 0
        /\ (Focus = "any" \/ (same /\ elapsed = Limit - 1))

\* The original path recorded independent cancellation but left the
\* shared-token exception to StoppedOutcome after cleanup.
Choose == CASE Fault = "old" /\ same -> "none"
            [] Fault = "token" /\ same -> "timeout"
            [] Fault = "strict" /\ same /\ elapsed = Limit -> "application"
            [] OTHER -> IF (same \/ Fault = "ignoreToken") /\ elapsed >= Limit
                        THEN "timeout" ELSE "application"
Catch ==
    /\ phase = "filter" /\ phase' = "waiting" /\ saved' = Choose
    /\ count' = IF Fault = "early" THEN 1 ELSE 0
    /\ outcome' = IF Fault = "early" THEN Choose ELSE "none"
    /\ UNCHANGED <<same, elapsed, leased, host, timer>>

\* Later events can occur on either side of completion and disposal.
\* A later timer event includes the passage of any remaining time.
HostStop ==
    /\ phase \in {"waiting", "disposed"} /\ ~host /\ Focus # "timer"
    /\ host' = TRUE
    /\ UNCHANGED <<same, elapsed, phase, leased, timer, saved, outcome, count>>
FireTimer ==
    /\ phase \in {"waiting", "disposed"} /\ ~timer /\ Focus # "host"
    /\ timer' = TRUE
    /\ UNCHANGED <<same, elapsed, phase, leased, host, saved, outcome, count>>

\* Focused controls require the selected signal *before* write completion.
FinishIO ==
    /\ phase = "waiting" /\ leased
    /\ (Focus = "any" \/ host \/ timer)
    /\ leased' = FALSE
    /\ UNCHANGED <<same, elapsed, phase, host, timer, saved, outcome, count>>
Dispose ==
    /\ phase = "waiting" /\ (~leased \/ Fault = "skipJoin")
    /\ phase' = "disposed"
    /\ UNCHANGED <<same, elapsed, leased, host, timer, saved, outcome, count>>
Publish ==
    /\ phase = "disposed" /\ phase' = "done"
    /\ outcome' = IF saved = "none" THEN (IF host THEN "cancelled" ELSE "timeout")
                  ELSE saved
    /\ count' = count + 1
    /\ UNCHANGED <<same, elapsed, leased, host, timer, saved>>

Cleanup == Catch \/ Dispose \/ Publish
Later == HostStop \/ FireTimer
Next == Cleanup \/ Later \/ FinishIO \/ (phase = "done" /\ UNCHANGED vars)
\* The owner and write must eventually proceed. Later is only required
\* for a focused witness. An ordinary execution need never see a signal.
Base == Init /\ [][Next]_vars /\ WF_vars(Cleanup) /\ (Focus = "any" \/ WF_vars(Later))
Spec == Base /\ WF_vars(FinishIO)

SafeLease == phase \in {"disposed", "done"} => ~leased
Once == count = (IF phase = "done" THEN 1 ELSE 0)
FirstCause == phase = "done" =>
    outcome = (IF ~same \/ elapsed < Limit THEN "application" ELSE "timeout")
Progress == <>(phase = "done")
=============================================================================
