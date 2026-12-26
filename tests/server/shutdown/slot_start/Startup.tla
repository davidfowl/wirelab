--------------------------- MODULE Startup ---------------------------
EXTENDS Naturals
CONSTANTS N, Fault, Extended
VARIABLES ready, gate, cause, exited, joined, returned, get, stopped
launch == <<ready, gate, cause, exited, joined, returned, get>>
vars == <<launch, stopped>>

\* One inherited queue with one GET. Setup runs synchronously to the gate
\* or fails at the next index. A faulted task is already complete when
\* observed. Only the preceding successful invocations need waking.
Init == /\ ready = 0 /\ gate = {} /\ cause = "none"
        /\ stopped = FALSE
        /\ exited = {} /\ joined = {} /\ returned = "none" /\ get = "queued"

Launching == gate = {} /\ cause = "none" /\ ready < N
Launch == /\ Launching /\ ready' = ready + 1
          /\ UNCHANGED <<gate, cause, exited, joined, returned, get, stopped>>

Fail == /\ Launching /\ cause' \in {"before", "faulted"}
        /\ UNCHANGED <<ready, gate, exited, joined, returned, get, stopped>>

\* A task for every slot does not establish ownership of the aggregate.
FailPool == /\ Extended /\ ready = N /\ gate = {} /\ cause = "none"
            /\ cause' = "aggregate"
            /\ UNCHANGED <<ready, gate, exited, joined, returned, get, stopped>>

\* Cancellation is observed before publication. Once slots are released
\* an accept can already be outstanding and needs a separate model.
Stop == /\ Extended /\ gate = {} /\ ~stopped
        /\ stopped' = TRUE /\ UNCHANGED launch

Publish == /\ gate = {} /\ (ready = N \/ cause # "none")
           /\ gate' = {ready = N /\ (cause = "none" \/ Fault = "aggregate")}
           /\ UNCHANGED <<ready, cause, exited, joined, returned, get, stopped>>

Accept == /\ ready > 0 /\ get = "queued"
          /\ (gate = {TRUE} \/ Fault = "early")
          /\ (~stopped \/ Fault = "late")
          /\ get' = "served"
          /\ UNCHANGED <<ready, gate, cause, exited, joined, returned, stopped>>

ExitSlot == /\ (gate = {FALSE} \/ (gate = {TRUE} /\ stopped))
            /\ \E i \in (1..ready) \ exited : exited' = exited \cup {i}
            /\ UNCHANGED <<ready, gate, cause, joined, returned, get, stopped>>

JoinSlot == /\ \E i \in exited \ joined : joined' = joined \cup {i}
            /\ UNCHANGED <<ready, gate, cause, exited, returned, get, stopped>>

\* "settled" restricts the missing-join control to executions where
\* all exits happened to run first. A snapshot cannot see the omission.
Rethrow == /\ gate = {FALSE} /\ returned = "none"
           /\ (joined = 1..ready \/ Fault = "skip" \/
               (Fault = "settled" /\ exited = 1..ready))
           /\ returned' = IF stopped /\ Fault = "mask" THEN "stop" ELSE cause
           /\ UNCHANGED <<ready, gate, cause, exited, joined, get, stopped>>

Stopped == /\ gate = {TRUE} /\ stopped /\ returned = "none"
           /\ joined = 1..ready /\ returned' = "stop"
           /\ UNCHANGED <<ready, gate, cause, exited, joined, get, stopped>>

Successor == /\ returned # "none" /\ get = "queued" /\ get' = "inherited"
             /\ UNCHANGED <<ready, gate, cause, exited, joined, returned, stopped>>

Done == get # "queued"
Next == Stop \/ Launch \/ Fail \/ FailPool \/ Publish \/ Accept \/ ExitSlot \/ JoinSlot \/ Rethrow
        \/ Stopped \/ Successor \/ (Done /\ UNCHANGED vars)
\* Finite, acyclic work until service. Weak fairness excludes permanent
\* stuttering while setup, cleanup or either server can make progress.
Spec == Init /\ [][Next]_vars /\ WF_vars(Next)

Committed == get = "served" => (gate = {TRUE} /\ ready = N /\ cause = "none" /\ ~stopped)
Original == IF cause # "none" THEN gate = {FALSE} /\ returned = cause
            ELSE stopped /\ gate = {TRUE} /\ returned = "stop"
Settled == returned # "none" => (Original /\ exited = 1..ready)
Drained == Settled /\ (returned # "none" => joined = 1..ready)
Preserved == (cause # "none" \/ stopped) /\ returned = "none" => get = "queued"
Progress == <>((get = "served" /\ ready = N) \/
              (get = "inherited" /\ Original))
=======================================================================
