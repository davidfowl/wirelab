------------------------- MODULE ClosePolicy --------------------------
EXTENDS Naturals
CONSTANT Fault
VARIABLES intent, compat, scenario, sent, forwarded, parsed, result
vars == <<intent, compat, scenario, sent, forwarded, parsed, result>>

\* Each event is one complete head. The relay may coalesce a 103 and
\* the final reply before the client checks the first head.
HasHint == scenario \in {"hint", "hint-close", "hint-length"}
Total == IF HasHint THEN 2 ELSE 1
Init == /\ intent \in {"connect", "upgrade"} /\ compat \in BOOLEAN
        /\ scenario \in {"closing", "inside", "hint", "hint-close", "hint-length"}
        /\ sent = 0 /\ forwarded = 0 /\ parsed = 0 /\ result = "pending"

Origin == /\ sent < Total /\ sent' = sent + 1
          /\ UNCHANGED <<intent, compat, scenario, forwarded, parsed, result>>
Relay == /\ forwarded < sent /\ forwarded' \in (forwarded+1)..sent
         /\ UNCHANGED <<intent, compat, scenario, sent, parsed, result>>
Interim == /\ parsed = 0 /\ HasHint /\ forwarded > 0
           /\ parsed' = 1
           /\ result' = IF (scenario = "hint-close" /\ Fault # "skip") \/
                            (scenario = "hint-length" /\ Fault # "framing")
                         THEN "retired" ELSE "pending"
           /\ UNCHANGED <<intent, compat, scenario, sent, forwarded>>
Final == /\ forwarded = Total /\ parsed = Total-1
         /\ parsed' = Total
         /\ result' = IF scenario # "closing" \/
                         (compat /\ Fault # "never" /\ (intent = "connect" \/ Fault = "scope"))
                       THEN "owner" ELSE "retired"
         /\ UNCHANGED <<intent, compat, scenario, sent, forwarded>>

Done == result # "pending"
Work == ~Done /\ (Origin \/ Relay \/ Interim \/ Final)
Next == Work \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)

\* A separate table of permitted outcomes. Every final is a 200
\* CONNECT or a nominated, matching, unframed 101 for Upgrade.
Allowed == scenario \in {"inside", "hint"} \/
           <<scenario, intent, compat>> = <<"closing", "connect", TRUE>>
Safe == result = "owner" => Allowed /\ parsed = Total
Useful == result = "retired" => ~Allowed
Ordered == parsed <= forwarded /\ forwarded <= sent /\ sent <= Total
Progress == <>Done
======================================================================
