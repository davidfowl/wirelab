---------------------------- MODULE PausedExit ----------------------------
CONSTANT SkipJoin
VARIABLES done, early
vars == <<done, early>>
Init == done = {} /\ early = {}

Event(name, needs) ==
    /\ name \notin done /\ needs \subseteq done
    /\ done' = done \cup {name} /\ UNCHANGED early
Cut == /\ "cut" \notin done
       /\ done' = done \cup {"cut"} /\ early' = done

\* A pending write is cancelled by forwarding the host token.
Cancel == \/ Event("entered", {})
          \/ Event("forward", {"entered"})
          \/ Event("cancelReturned", {"forward"})
          \/ Event("awaitExit", {"forward"})
          \/ Event("returning", {"awaitExit"})
          \/ Event("leaseFree", {"returning"})

\* Cancellation permits the producer to drain the lease independently
\* of publication of the failed write to the reporting continuation.
Cleanup == \/ Event("disposed", {"leaseFree"})
           \/ Event("closed", {"disposed"})
           \/ Event("released", {"closed"})
           \/ Event("result", {"released"})
Reports == \/ Event("interrupted", {"leaseFree"})
           \/ Event("seen", {"interrupted"})
           \/ Event("reported", {"interrupted"})
           \/ Event("joined", {"reported", "result"})
           \/ Event("stop", IF SkipJoin THEN {"result"} ELSE {"joined"})

Step == Cancel \/ Cleanup \/ Reports \/ Cut
Done == {"cancelReturned", "joined", "seen", "stop", "cut"} \subseteq done
Next == Step \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Step)
Progress == <>Done

Ordered == /\ ("released" \in done => {"disposed", "closed", "returning"} \subseteq done)
           /\ ("reported" \in done => {"forward", "awaitExit", "returning"} \subseteq done)
           /\ ("result" \in done => "released" \in done)
Joined == "stop" \in done => {"result", "reported", "joined"} \subseteq done

\* Require completed schedules with the portable allowance in each gap.
PromptForward == (Done /\ "entered" \in early) => "forward" \in early
PromptRelease == (Done /\ {"reported", "seen", "closed", "cancelReturned"} \subseteq early)
                 => "released" \in early
CancelFirst == "awaitExit" \in done => "cancelReturned" \in done
AwaitFirst == "cancelReturned" \in done => "awaitExit" \in done
ReportFirst == "result" \in done => "interrupted" \in done
DisposeFirst == "reported" \in done => "disposed" \in done
============================================================================
