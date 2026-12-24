--------------------------- MODULE Retirement ---------------------------
EXTENDS Naturals
CONSTANT Fault
VARIABLES phase, cancelled, sampled, result, owner, cleanup, returned, diagnostic
vars == <<phase,cancelled,sampled,result,owner,cleanup,returned,diagnostic>>

\* One in-flight exchange has already attempted I/O. Model an explicit
\* DisposeAsync as a separate caller. Only the owner observes its close.
Init == /\ phase = "busy" /\ cancelled = FALSE /\ sampled = FALSE
        /\ result = "none" /\ returned = "none" /\ diagnostic = "none"
        /\ owner = "http" /\ cleanup = "none"
Cancel == /\ ~cancelled /\ phase \in {"busy","claim"}
          /\ cancelled' = TRUE
          /\ UNCHANGED <<phase,sampled,result,owner,cleanup,returned,diagnostic>>
Explicit == /\ owner = "http"
            /\ owner' = "caller" /\ cleanup' = "pending"
            /\ UNCHANGED <<phase,cancelled,sampled,result,returned,diagnostic>>
\* A valid switch reply has arrived, possibly after cancellation.
Sample == /\ phase = "busy" /\ sampled' = cancelled /\ phase' = "claim"
          /\ UNCHANGED <<cancelled,result,owner,cleanup,returned,diagnostic>>
Accept == /\ phase = "claim" /\ (~sampled \/ Fault = "ignore")
          /\ (owner = "http" \/ Fault = "steal")
          /\ owner' = "protocol" /\ phase' = "done"
          /\ result' = "handoff" /\ returned' = "handoff"
          /\ UNCHANGED <<cancelled,sampled,cleanup,diagnostic>>
Finish == /\ phase = "busy" \/ (phase = "claim" /\ (sampled \/ owner # "http"))
          /\ result' \in IF phase = "busy" THEN {"failure","final","cancel","read","refused"}
                         ELSE IF sampled THEN {"cancel"} ELSE {"disposed"}
          /\ phase' = "retire"
          /\ UNCHANGED <<cancelled,sampled,owner,cleanup,returned,diagnostic>>
Retire == /\ phase = "retire"
          /\ IF owner = "http"
                THEN /\ owner' = "automatic" /\ cleanup' = "pending"
                     /\ phase' = IF Fault = "early" THEN "done" ELSE "waiting"
                     /\ returned' = IF Fault = "early" THEN result ELSE "none"
                ELSE /\ phase' = "done" /\ returned' = result
                     /\ UNCHANGED <<owner,cleanup>>
          /\ UNCHANGED <<cancelled,sampled,result,diagnostic>>
Complete == /\ cleanup = "pending" /\ cleanup' \in {"ok","error"}
            /\ IF phase = "waiting"
                  THEN /\ phase' = "done"
                       /\ returned' = CASE Fault = "mask" /\ cleanup' = "error" -> "cleanup"
                                         [] Fault = "reset" /\ result = "read" -> "refused"
                                         [] Fault = "hide" /\ result = "refused" /\ cleanup' = "error" -> "cleanup"
                                         [] OTHER -> result
                       /\ diagnostic' = IF cleanup' = "error" THEN "error" ELSE "none"
                  ELSE UNCHANGED <<phase,returned,diagnostic>>
            /\ UNCHANGED <<cancelled,sampled,result,owner>>
Done == phase = "done" /\ cleanup # "pending"
Work == Cancel \/ Explicit \/ Sample \/ Accept \/ Finish \/ Retire \/ Complete
Next == Work \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)
OneOwner == owner = "protocol" => cleanup = "none"
Sampled == sampled => returned # "handoff"
Joined == (phase = "done" /\ owner = "automatic") => cleanup # "pending"
Primary == phase = "done" => returned = result
Diagnostic == (phase = "done" /\ owner = "automatic" /\ cleanup = "error") => diagnostic = "error"
\* Deliberately too strong. Cancellation can race after the sample.
Absolute == Fault # "absolute" \/ ~(cancelled /\ returned = "handoff")
Progress == <>Done
=========================================================================
