------------------------------- MODULE Decision -------------------------------
CONSTANT Hold
VARIABLES phase, expired, token, sample, post, released, lines, client
vars == <<phase, expired, token, sample, post, released, lines, client>>
Task == IF phase \in {"written", "interrupted"} THEN phase ELSE "pending"

Init == /\ phase = "sending" /\ expired = FALSE /\ token = FALSE
        /\ sample = "unset" /\ post = "none" /\ released = FALSE
        /\ lines = "empty" /\ client = "reading"

Socket == /\ phase = "sending" /\ phase' = "sent"
          /\ UNCHANGED <<expired, token, sample, post, released, lines, client>>

\* Focus on successful transport before expiry. Callback and token
\* delivery need not run in the same order on different workers.
Expire == /\ phase # "sending" /\ ~expired /\ expired' = TRUE
          /\ UNCHANGED <<phase, token, sample, post, released, lines, client>>
Callback == /\ expired /\ sample = "unset" /\ sample' = Task
            /\ UNCHANGED <<phase, expired, token, post, released, lines, client>>
Cancel == /\ expired /\ ~token /\ token' = TRUE
          /\ UNCHANGED <<phase, expired, sample, post, released, lines, client>>

Check == /\ phase = "sent" /\ (Hold # "check" \/ (sample # "unset" /\ token))
         /\ phase' = IF token THEN "rejected" ELSE "passed"
         /\ UNCHANGED <<expired, token, sample, post, released, lines, client>>

\* Decision.Leave records both outcomes. A successful Check can be
\* descheduled before it records success relative to the callback sample.
Witness == /\ phase \in {"passed", "rejected"} /\ post = "none"
           /\ post' = IF phase = "rejected" THEN "failed"
                      ELSE IF sample = "unset" THEN "before" ELSE "after"
           /\ UNCHANGED <<phase, expired, token, sample, released, lines, client>>

\* SendAsync clears busy and signals a waiting producer in finally,
\* before the public write task necessarily publishes a terminal result.
Release == /\ ~released /\ post # "none"
           /\ (phase = "rejected" \/ Hold # "commit" \/ sample # "unset")
           /\ released' = TRUE /\ UNCHANGED <<phase, expired, token, sample, post, lines, client>>
Complete == /\ Task = "pending" /\ released
            /\ (phase = "rejected" \/ Hold # "lease" \/ client = "interrupted 3")
            /\ phase' = IF phase = "rejected" THEN "interrupted" ELSE "written"
            /\ UNCHANGED <<expired, token, sample, post, released, lines, client>>

\* Writer 3 remains blocked until interrupted. Writer 1 cannot report first.
Report3 == /\ expired /\ lines = "empty" /\ lines' = "3"
           /\ UNCHANGED <<phase, expired, token, sample, post, released, client>>
Report2 == /\ Task # "pending" /\ lines = "3" /\ lines' = "3 then 2"
           /\ UNCHANGED <<phase, expired, token, sample, post, released, client>>

Body == /\ phase # "sending" /\ client = "reading" /\ client' = "full"
        /\ UNCHANGED <<phase, expired, token, sample, post, released, lines>>
EOF == /\ client = "full" /\ released /\ (token \/ lines = "3 then 2")
       /\ client' = "eof" /\ UNCHANGED <<phase, expired, token, sample, post, released, lines>>
Observe == /\ client = "eof" /\ lines # "empty" /\ client' = "interrupted 3"
           /\ UNCHANGED <<phase, expired, token, sample, post, released, lines>>

Seen == client = "interrupted 3"
Done == Seen /\ lines = "3 then 2" /\ sample # "unset" /\ token
Next == Socket \/ Check \/ Witness \/ Release \/ Complete \/ Expire \/ Callback \/ Cancel
        \/ Report3 \/ Report2 \/ Body \/ EOF \/ Observe \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Next)
Progress == <>Done

Evidence == /\ (Seen => expired /\ released /\ lines # "empty")
            /\ (Task # "pending" => released)
            /\ (Seen /\ Task = "pending" => token /\ lines = "3")
            /\ (Task = "written" => post \in {"before", "after"})
            /\ (Task = "interrupted" => post = "failed")
            /\ (sample \in {"written", "interrupted"} => sample = Task)
            /\ (Hold = "check" => (sample # "written" /\ Task # "written"))
            /\ (Hold = "commit" => sample # "written")
            /\ (Hold = "lease" /\ Task = "written" => Seen)

\* Negate specific observations to require reachable traces in the runner.
NoInterrupted == ~(Done /\ sample = "pending" /\ Task = "interrupted")
NoCommitted == ~(Done /\ sample = "pending" /\ post = "before" /\ Task = "written")
NoReported == ~(Done /\ sample = "written")
NoLateMarker == ~(Done /\ sample = "pending" /\ post = "after" /\ Task = "written")
NoPending == ~(Seen /\ sample = "pending" /\ post = "before" /\ Task = "pending")
===============================================================================
