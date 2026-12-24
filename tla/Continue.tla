-------------------------- MODULE Continue --------------------------
EXTENDS Naturals, Sequences
CONSTANTS Fault, Extra
VARIABLES forwarded, origin, wire, seen, sent, delivered
vars == <<forwarded, origin, wire, seen, sent, delivered>>
Init == /\ forwarded = FALSE /\ origin = <<>> /\ wire = <<>>
        /\ seen = 0 /\ sent = 0 /\ delivered = FALSE
Final(q) == IF Len(q) = 0 THEN FALSE ELSE q[Len(q)] >= 200
Done == Final(wire) /\ seen = Len(wire)
\* A request head with Expect has reached the proxy.
Route ==
    /\ ~forwarded /\ wire = <<>>
    /\ \/ /\ forwarded' = FALSE /\ wire' = <<417>>
       \/ /\ forwarded' = TRUE
          /\ wire' \in (IF Extra THEN {<<100>>,<<103,100>>} ELSE {<<>>,<<103>>})
    /\ UNCHANGED <<origin,seen,sent,delivered>>
Decide ==
    /\ forwarded /\ origin = <<>>
    /\ origin' \in {<<417>>, <<100>>}
    /\ UNCHANGED <<forwarded,wire,seen,sent,delivered>>
Finish ==
    /\ origin = <<100>> /\ delivered
    /\ origin' = <<100,200>>
    /\ UNCHANGED <<forwarded,wire,seen,sent,delivered>>
RangeWire == {wire[i] : i \in 1..Len(wire)}
Relayed == Len(wire) - (IF 103 \in RangeWire THEN 1 ELSE 0) - (IF Extra THEN 1 ELSE 0)
Relay ==
    /\ forwarded /\ Relayed < Len(origin)
    /\ Fault # "hold" \/ delivered \/ origin[Relayed+1] # 100
    /\ wire' = Append(wire,origin[Relayed+1])
    /\ UNCHANGED <<forwarded,origin,seen,sent,delivered>>
Consume ==
    /\ seen < Len(wire)
    /\ seen' = seen+1
    /\ sent' = IF (wire[seen+1] = 100 \/ (Fault = "hint" /\ wire[seen+1] = 103))
                  /\ (sent = 0 \/ Fault = "twice") THEN sent+1 ELSE sent
    /\ UNCHANGED <<forwarded,origin,wire,delivered>>
Deliver ==
    /\ sent > 0 /\ ~delivered /\ ~Final(origin)
    /\ delivered' = TRUE
    /\ UNCHANGED <<forwarded,origin,wire,seen,sent>>
Work == Route \/ Decide \/ Finish \/ Relay \/ Consume \/ Deliver
Next == Work \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)
Granted == sent > 0 => (\E i \in 1..seen : wire[i] = 100)
Once == sent <= 1
NoRejectedBody == origin = <<417>> => sent = 0
Completion == <>Done
=====================================================================
