--------------------------- MODULE Connect ---------------------------
EXTENDS Naturals
CONSTANT Fault
VARIABLES compat, status, closing, stage, host, origin, owner, inner
vars == <<compat, status, closing, stage, host, origin, owner, inner>>

\* A completed HEAD/GET batch leaves the proxy connection idle.
\* One distinct destination. The proxy may send its final LF after
\* the origin has queued data. Rejection is terminal for this attempt.
Init == /\ compat \in BOOLEAN /\ status \in {200, 299, 403, 502}
        /\ closing \in BOOLEAN /\ stage = "idle" /\ host = "unset"
        /\ origin = "waiting" /\ owner = "http" /\ inner = FALSE
Issue == /\ stage = "idle" /\ stage' = "sent"
         /\ host' = IF Fault = "default" THEN "proxy" ELSE "destination"
         /\ UNCHANGED <<compat, status, closing, origin, owner, inner>>
Reply == /\ stage = "sent" /\ stage' = "head"
         /\ origin' = IF status < 300 THEN "ready" ELSE "absent"
         /\ UNCHANGED <<compat, status, closing, host, owner, inner>>
Queue == /\ origin = "ready" /\ origin' = "queued"
         /\ UNCHANGED <<compat, status, closing, stage, host, owner, inner>>
LastLF == /\ stage = "head" /\ stage' = "complete"
          /\ UNCHANGED <<compat, status, closing, host, origin, owner, inner>>
Commit == /\ owner = "http"
          /\ (stage = "complete" \/ (Fault = "early" /\ stage = "head" /\ status = 200 /\ closing /\ compat))
          /\ owner' = IF (status < 300 \/ Fault = "denied") /\
                          (~closing \/ (compat /\ Fault # "strict") \/ Fault = "ignore")
                      THEN "tunnel" ELSE "closed"
          /\ UNCHANGED <<compat, status, closing, stage, host, origin, inner>>
Read == /\ owner = "tunnel" /\ origin = "queued" /\ ~inner /\ inner' = TRUE
        /\ UNCHANGED <<compat, status, closing, stage, host, origin, owner>>
Done == owner = "closed" \/ inner
Work == ~Done /\ (Issue \/ Reply \/ Queue \/ LastLF \/ Commit \/ Read)
Next == Work \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)
Destination == stage # "idle" => host = "destination"
Boundary == owner # "http" => stage = "complete"
Grant == owner = "tunnel" => status \in {200,299} /\ (closing => compat)
Accept == owner = "closed" => status \in {403,502} \/ (closing /\ ~compat)
Progress == <>Done
=====================================================================
