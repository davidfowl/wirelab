--------------------------- MODULE Renew ---------------------------
EXTENDS Naturals

CONSTANT Retry
VARIABLES pc, closed, fresh, calls, handled, late
vars == <<pc, closed, fresh, calls, handled, late>>

\* One logical GET after a verified response. 'marked' is an explicit
\* nonreusable connection. Otherwise sample before calling SendAsync.
Init == /\ pc \in {"marked", "idle"}
        /\ closed = FALSE /\ fresh = FALSE /\ late = FALSE
        /\ calls = 0 /\ handled = 0

Move(next) == /\ pc' = next
              /\ UNCHANGED <<closed, fresh, calls, handled, late>>

\* Transport close can become visible between any two operations on it.
Fin == /\ pc \in {"idle","ready","sent","processed","reading"}
       /\ ~closed /\ closed' = TRUE
       /\ UNCHANGED <<pc, fresh, calls, handled, late>>

Discard == /\ pc = "marked" \/ (pc = "idle" /\ closed)
           /\ Move("connect")
Quiet == /\ pc = "idle" /\ ~closed /\ Move("ready")
\* Unexpected idle data, an observation error, a failed connection, or
\* a terminal submission/read error. None authorizes a replacement.
Error == /\ pc \in {"idle","connect","sent","processed","reading"}
         /\ ~closed \/ pc = "connect"
         /\ Move("failed")
Connect == /\ pc = "connect" /\ ~fresh
           /\ fresh' = TRUE /\ closed' = FALSE /\ pc' = "ready"
           /\ UNCHANGED <<calls, handled, late>>

\* Invocation counts even if no byte reaches the server.
Submit == /\ pc = "ready" /\ pc' = "sent" /\ calls' = calls + 1
          /\ late' = (~fresh /\ closed)
          /\ UNCHANGED <<closed, fresh, handled>>
Process == /\ pc = "sent" /\ ~closed
           /\ pc' = "processed" /\ handled' = handled + 1
           /\ UNCHANGED <<closed, fresh, calls, late>>
FirstByte == /\ pc = "processed" /\ ~closed /\ Move("reading")
Verify == /\ pc = "reading" /\ ~closed /\ Move("verified")

\* Only the mutant treats a post-submission EOF with zero response
\* bytes as permission to submit on a new connection.
EOF == /\ pc \in {"sent","processed","reading"} /\ closed
       /\ Move(IF Retry /\ ~fresh /\ pc # "reading" THEN "connect" ELSE "failed")

Done == pc \in {"verified","failed"}
Next == Fin \/ Discard \/ Quiet \/ Error \/ Connect \/ Submit \/ Process
        \/ FirstByte \/ Verify \/ EOF \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars
OneCall == calls <= 1
OneEffect == handled <= 1
\* Deliberately too strong. A quiet sample is not a guarantee.
NoLateLoss == ~(late /\ pc = "failed" /\ handled = 0)
\* This assertion misses a duplicate hidden by the final verified reply.
ReplyHasCause == pc = "verified" => handled >= 1
NoHiddenDuplicate == pc = "verified" => handled = 1
====================================================================
