---------------------------- MODULE Overlap ----------------------------
CONSTANTS WaitForExit, Dependent, StopEarly
VARIABLES old, candidate, get, post
vars == <<old, candidate, get, post>>

\* A already sent 100 Continue. The supervisor keeps the listening socket.
Init == /\ old = "serving" /\ candidate = "checking"
        /\ get = "absent" /\ post = "held"

Check == /\ candidate = "checking"
         /\ candidate' \in {"ready", "failed"}
         /\ UNCHANGED <<old, get, post>>

Stop == /\ old = "serving" /\ (candidate = "ready" \/ StopEarly)
        /\ old' = "draining"
        /\ UNCHANGED <<candidate, get, post>>

\* On refusal the next GET exercises A. Otherwise it waits in the backlog.
Queue == /\ get = "absent" /\ (candidate = "failed" \/ old = "draining")
         /\ get' = "queued"
         /\ UNCHANGED <<old, candidate, post>>

Permit == /\ candidate = "ready"
          /\ IF WaitForExit THEN old = "gone" ELSE old # "serving"
          /\ candidate' = "active"
          /\ UNCHANGED <<old, get, post>>

Accept == /\ get = "queued"
          /\ \/ /\ old = "serving" /\ get' = "A"
             \/ /\ candidate = "active" /\ get' = "B"
          /\ UNCHANGED <<old, candidate, post>>

Reply == /\ get \in {"A", "B"} /\ get' = "answered"
         /\ UNCHANGED <<old, candidate, post>>

FinishPost == /\ post = "held" /\ get # "absent"
              /\ (~Dependent \/ get = "answered")
              /\ post' = "answered"
              /\ UNCHANGED <<old, candidate, get>>

Exit == /\ old = "draining" /\ post = "answered"
        /\ old' = "gone" /\ UNCHANGED <<candidate, get, post>>

Done == /\ post = "answered" /\ get = "answered"
        /\ IF candidate = "failed" THEN old = "serving" ELSE old = "gone"

Advance == Check \/ Stop \/ Queue \/ Permit \/ Accept \/ Reply \/ FinishPost \/ Exit
Next == Advance \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Advance)

Barrier == /\ (candidate \in {"checking", "failed"} => old = "serving")
           /\ (candidate = "active" => old # "serving")
           /\ (get = "B" => candidate = "active")
           /\ (get = "A" => candidate = "failed")
           /\ (old = "gone" => post = "answered")
Progress == <>Done
========================================================================
