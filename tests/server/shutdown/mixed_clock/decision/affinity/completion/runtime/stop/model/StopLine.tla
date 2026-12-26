----------------------------- MODULE StopLine -----------------------------
CONSTANT SkipJoin
VARIABLES done, early
vars == <<done, early>>
Init == done = {} /\ early = {}

\* Record events once. Cut freezes the set at or before the allowance.
Event(name, needs) ==
    /\ name \notin done /\ needs \subseteq done
    /\ done' = done \cup {name} /\ UNCHANGED early
Cut == /\ "cut" \notin done
       /\ done' = done \cup {"cut"} /\ early' = done

\* The last writer LF and the listener result need not be ordered.
Host == \/ Event("result", {})
        \/ Event("lastLF", {})
        \/ Event("reportsDone", {"lastLF"})
        \/ Event("joined", {"result", "reportsDone"})
        \/ Event("dump", IF SkipJoin THEN {"result", "lastLF"} ELSE {"joined"})
        \/ Event("dumped", {"dump"})
        \/ Event("write", {"dumped"})
        \/ Event("stopLF", {"write"})
        \/ Event("written", {"stopLF"})

\* The stop read can start with the stop LF already in the pipe.
Client == \/ Event("lastRead", {"lastLF"})
          \/ Event("begin", {"lastRead"})
          \/ Event("read", {"begin", "stopLF"})
          \/ Event("returned", {"read"})
          \/ Event("elapsed", {"returned"})

Done == {"cut", "joined", "written", "elapsed"} \subseteq done
Step == Host \/ Client \/ Cut
Next == Step \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Step)
Progress == <>Done

Joined == "write" \in done => {"result", "reportsDone", "joined", "dumped"} \subseteq done
Ordered == /\ ("read" \in done => {"lastRead", "stopLF", "dumped"} \subseteq done)
           /\ ("elapsed" \in early =>
                 {"result", "joined", "dumped", "stopLF", "read", "returned"} \subseteq early)

\* False claims. Demand an on-time read AND write return for the first witness.
LateImpliesLateResult ==
    (Done /\ "elapsed" \notin early /\ "returned" \notin early
          /\ {"read", "written"} \subseteq early) => "result" \notin early
LateImpliesEarlyResult ==
    (Done /\ "elapsed" \notin early /\ "begin" \in early) => "result" \in early
NoHostDelay == (Done /\ "dumped" \in early) => "write" \in early
WriteFirst == "read" \in done => "written" \in done
ReadFirst == "written" \in done => "read" \in done
============================================================================
