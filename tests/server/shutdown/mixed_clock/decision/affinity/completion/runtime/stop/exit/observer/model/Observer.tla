----------------------------- MODULE Observer -----------------------------
CONSTANTS Deferred, Fault
VARIABLES done, early
vars == <<done, early>>
Init == done = {} /\ early = {}
Event(name, needs) ==
    /\ name \notin done /\ needs \subseteq done
    /\ done' = done \cup {name} /\ UNCHANGED early
Cut == /\ "cut" \notin done
       /\ done' = done \cup {"cut"} /\ early' = done

\* The callback runs synchronously before the paused connection callback.
Samples == \/ Event("start2", IF Deferred THEN {"joined"} ELSE {"callback"})
           \/ Event("end2", {"start2"})
           \/ Event("start3", {"end2"})
           \/ Event("end3", {"start3"})
           \/ Event("sampled", {"end3"})
Cancel == \/ Event("callback", {})
          \/ Event("entered", IF Deferred THEN {"callback"} ELSE {"sampled"})
          \/ Event("forward", {"entered"})
          \/ Event("returned", {"forward"})
          \/ Event("transport", {"forward"})
          \/ Event("interrupted", {"transport"})
          \/ Event("released", {"transport"})

\* Only the hold control makes writer 2 depend on Decision.Sampled.
Gate == IF Fault = "hold" THEN {"sampled"} ELSE {}
Host == \/ Event("otherReports", Gate)
        \/ Event("listener", {"released"} \cup Gate)
        \/ Event("joined", IF Fault = "skip" THEN {"listener"}
                           ELSE {"listener", "interrupted", "otherReports"})
        \/ Event("dump", {"joined", "sampled"})
        \/ Event("stop", {"dump"})

Step == Samples \/ Cancel \/ Host \/ Cut
Done == {"cut", "returned", "interrupted", "otherReports", "stop"} \subseteq done
Next == Step \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Step)
Progress == <>Done

Joined == "joined" \in done => {"listener", "interrupted", "otherReports"} \subseteq done
Ordered == /\ ("start3" \in done => "end2" \in done)
           /\ ("stop" \in done => {"joined", "end3", "dump"} \subseteq done)
           /\ IF Deferred THEN ("start2" \in done => "joined" \in done)
              ELSE ("entered" \in done => "sampled" \in done)

During == "start2" \in early /\ "end2" \notin early
Placement == During =>
    /\ {"start3", "dump", "stop"} \cap early = {}
    /\ IF Deferred THEN {"entered", "forward", "listener", "interrupted", "otherReports", "joined"} \subseteq early
       ELSE "entered" \notin early
NoCutInside == ~(Done /\ During /\ "otherReports" \in early)
============================================================================
