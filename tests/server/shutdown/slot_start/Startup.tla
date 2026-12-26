--------------------------- MODULE Startup ---------------------------
EXTENDS Naturals
CONSTANTS N, Fault
VARIABLES ready, gate, cause, exited, joined, returned, get
vars == <<ready, gate, cause, exited, joined, returned, get>>

\* One inherited queue with one GET. Setup runs synchronously to the gate
\* or fails at the next index. A faulted task is already complete when
\* observed. Only the preceding successful invocations need waking.
Init == /\ ready = 0 /\ gate = {} /\ cause = "none"
        /\ exited = {} /\ joined = {} /\ returned = "none" /\ get = "queued"

Launching == gate = {} /\ cause = "none" /\ ready < N
Launch == /\ Launching /\ ready' = ready + 1
          /\ UNCHANGED <<gate, cause, exited, joined, returned, get>>

Fail == /\ Launching /\ cause' \in {"before", "faulted"}
        /\ UNCHANGED <<ready, gate, exited, joined, returned, get>>

Publish == /\ gate = {} /\ (ready = N \/ cause # "none")
           /\ gate' = {ready = N}
           /\ UNCHANGED <<ready, cause, exited, joined, returned, get>>

Accept == /\ ready > 0 /\ get = "queued"
          /\ (gate = {TRUE} \/ Fault = "early")
          /\ get' = "served"
          /\ UNCHANGED <<ready, gate, cause, exited, joined, returned>>

ExitSlot == /\ gate = {FALSE}
            /\ \E i \in (1..ready) \ exited : exited' = exited \cup {i}
            /\ UNCHANGED <<ready, gate, cause, joined, returned, get>>

JoinSlot == /\ \E i \in exited \ joined : joined' = joined \cup {i}
            /\ UNCHANGED <<ready, gate, cause, exited, returned, get>>

\* "settled" restricts the missing-join control to executions where
\* all exits happened to run first. A snapshot cannot see the omission.
Rethrow == /\ gate = {FALSE} /\ returned = "none"
           /\ (joined = 1..ready \/ Fault = "skip" \/
               (Fault = "settled" /\ exited = 1..ready))
           /\ returned' = cause
           /\ UNCHANGED <<ready, gate, cause, exited, joined, get>>

Successor == /\ returned # "none" /\ get = "queued" /\ get' = "inherited"
             /\ UNCHANGED <<ready, gate, cause, exited, joined, returned>>

Done == get # "queued"
Next == Launch \/ Fail \/ Publish \/ Accept \/ ExitSlot \/ JoinSlot \/ Rethrow
        \/ Successor \/ (Done /\ UNCHANGED vars)
\* Finite, acyclic work until service. Weak fairness excludes permanent
\* stuttering while setup, cleanup or either server can make progress.
Spec == Init /\ [][Next]_vars /\ WF_vars(Next)

Committed == get = "served" => (gate = {TRUE} /\ ready = N /\ cause = "none")
Settled == returned # "none" =>
           (gate = {FALSE} /\ exited = 1..ready /\ returned = cause)
Drained == returned # "none" =>
           (gate = {FALSE} /\ joined = 1..ready /\ exited = joined /\ returned = cause)
Preserved == cause # "none" /\ returned = "none" => get = "queued"
Progress == <>((get = "served" /\ ready = N) \/
              (get = "inherited" /\ cause # "none" /\ returned = cause))
=======================================================================
