------------------------ MODULE AddressLimit ------------------------
EXTENDS Naturals, FiniteSets
CONSTANT Fault
VARIABLES phase, seen, charged
vars == <<phase, seen, charged>>
\* Enough global slots to isolate the address decision. Peers 1..3
\* contend for the same key. Peer 4 belongs to a different address.
Key == <<"A", "A", "A", "B">>
Keys == {"A", "B"}
Peers == DOMAIN Key
Limit == 2

Init == /\ phase = [p \in Peers |-> "waiting"]
        /\ seen = [p \in Peers |-> FALSE]
        /\ charged = [k \in Keys |-> 0]

Observe(p) ==
    /\ phase[p] = "waiting"
    /\ phase' = [phase EXCEPT ![p] = "pending"]
    /\ seen' = [seen EXCEPT ![p] = charged[Key[p]] < Limit]
    /\ UNCHANGED charged

\* A worker may have observed capacity before a competing accept.
\* Check and claim together at the point ownership actually transfers.
Decide(p) ==
    LET k == Key[p]
        allow == CASE Fault = "stale" -> seen[p]
                   [] Fault = "global" -> charged["A"] + charged["B"] < Limit
                   [] Fault = "denyA" -> k # "A"
                   [] OTHER -> charged[k] < Limit
    IN /\ phase[p] = "pending"
       /\ phase' = [phase EXCEPT ![p] = IF allow THEN "live" ELSE "refused"]
       /\ charged' = IF allow THEN [charged EXCEPT ![k] = @ + 1] ELSE charged
       /\ UNCHANGED seen

Finish(p) ==
    /\ phase[p] = "live"
    /\ phase' = [phase EXCEPT ![p] = "draining"]
    /\ charged' = IF Fault = "early" THEN [charged EXCEPT ![Key[p]] = @ - 1] ELSE charged
    /\ UNCHANGED seen

\* A read error may skip graceful teardown. Both exits owe one release.
Close(p) ==
    /\ phase[p] \in {"live", "draining"}
    /\ phase' = [phase EXCEPT ![p] = "closed"]
    /\ charged' = IF (Fault = "leak" /\ phase[p] = "live") \/
                      (Fault = "early" /\ phase[p] = "draining")
                  THEN charged ELSE [charged EXCEPT ![Key[p]] = @ - 1]
    /\ UNCHANGED seen

Work == \E p \in Peers : Observe(p) \/ Decide(p) \/ Finish(p) \/ Close(p)
Done == \A p \in Peers : phase[p] \in {"closed", "refused"}
Next == Work \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)
Live(k) == {p \in Peers : Key[p] = k /\ phase[p] \in {"live", "draining"}}
Bound == \A k \in Keys : Cardinality(Live(k)) <= Limit
Accounting == \A k \in Keys : charged[k] = Cardinality(Live(k))
\* Every refusal must be justified at the decision, even for a key
\* that saw an earlier refusal. A check of peer 4 alone misses denyA.
Eligible == [][\A p \in Peers :
    (phase[p] = "pending" /\ phase'[p] = "refused") =>
        Cardinality(Live(Key[p])) >= Limit]_vars
Completion == <>Done
======================================================================
