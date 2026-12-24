--------------------------- MODULE UploadRace ---------------------------
EXTENDS Naturals, Sequences
CONSTANTS Fault, Source, Size, Window
ASSUME Source \in {"pipe", "file", "finite"} /\ Window > 0 /\ Size > Window+1
VARIABLES wire, seen, grants, sent, taken, final, stopped, outcome
vars == <<wire,seen,grants,sent,taken,final,stopped,outcome>>
Init == /\ wire = <<>> /\ seen = 0 /\ grants = 0 /\ sent = 0 /\ taken = 0
        /\ final = 0 /\ stopped = FALSE /\ outcome = "pending"
Done == outcome # "pending"
\* The proxy can issue hints and a local grant. Direct peers send just a grant.
Proxy == Source = "pipe"
Offer ==
    /\ wire = <<>>
    /\ wire' = IF Proxy THEN <<103,100>> ELSE <<100>>
    /\ UNCHANGED <<seen,grants,sent,taken,final,stopped,outcome>>
\* The origin consumes a unit, then refuses or continues to a complete message.
Drain ==
    /\ taken < sent /\ (taken = 0 \/ Source = "finite")
    /\ taken' = taken+1
    /\ UNCHANGED <<wire,seen,grants,sent,final,stopped,outcome>>
Decide ==
    /\ final = 0
    /\ \/ /\ Source # "finite" /\ taken = 1 /\ final' = 417
       \/ /\ Source = "finite" /\ taken = Size /\ final' = 200
    /\ UNCHANGED <<wire,seen,grants,sent,taken,stopped,outcome>>
\* In the proxy case the origin's own 100 arrives with the final response.
Relay ==
    /\ final # 0 /\ wire = (IF Proxy THEN <<103,100>> ELSE <<100>>)
    /\ wire' = IF Proxy THEN wire \o <<100,final>> ELSE Append(wire,final)
    /\ UNCHANGED <<seen,grants,sent,taken,final,stopped,outcome>>
Write ==
    /\ grants > 0 /\ (~stopped \/ Fault = "write") /\ sent < Size /\ sent - taken < Window
    /\ Source # "pipe" \/ sent = 0
    /\ sent' = sent+1
    /\ UNCHANGED <<wire,seen,grants,taken,final,stopped,outcome>>
Observe ==
    /\ seen < Len(wire)
    /\ Fault # "serial" \/ grants = 0 \/ sent = Size
    /\ seen' = seen+1
    /\ LET status == wire[seen+1] IN
        /\ grants' = IF (status = 100 \/ (Fault = "hint" /\ status = 103))
                       /\ (grants = 0 \/ Fault = "twice") THEN grants+1 ELSE grants
        /\ stopped' = (status = 417)
    /\ UNCHANGED <<wire,sent,taken,final,outcome>>
Publish ==
    /\ final # 0 /\ seen = Len(wire) /\ wire[seen] = final
    /\ Fault # "join" \/ sent = Size
    /\ outcome' = IF final = 200 \/ Fault = "publish" THEN "success" ELSE "failed"
    /\ UNCHANGED <<wire,seen,grants,sent,taken,final,stopped>>
Work == ~Done /\ (Offer \/ Drain \/ Decide \/ Relay \/ Write \/ Observe \/ Publish)
Next == Work \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)
Unfair == Init /\ [][Next]_vars
Bound == taken <= sent /\ sent <= Size /\ sent - taken <= Window /\ seen <= Len(wire)
Once == grants <= 1
Granted == grants > 0 => \E i \in 1..seen : wire[i] = 100
Complete == outcome = "success" => final = 200 /\ taken = Size
NoMoreWrites == [][stopped => sent' = sent]_vars
Progress == <>Done
========================================================================
