---------------------------- MODULE Recheck ----------------------------
EXTENDS Naturals
CONSTANT Fault
VARIABLES phase, arrived, sampled, read
vars == <<phase, arrived, sampled, read>>

\* Start at ReadCancelled in #151 with a live head token and one waiter.
\* One valid follow-up GET, split into first byte and remainder. No third
\* request. The old receive consumed nothing. Arrival is independent of
\* cancellation and can still beat Shutdown after a final empty sample.
Init == /\ phase = "check" /\ arrived = 0 /\ sampled = 0 /\ read = 0
Arrive == /\ arrived < 2 /\ phase \in {"check", "retry", "partial", "empty"}
          /\ arrived' \in (arrived + 1)..2
          /\ UNCHANGED <<phase, sampled, read>>

\* The observer records the queue even in the build that skips the check.
Check == /\ phase = "check"
         /\ sampled' = arrived
         /\ phase' = IF arrived > 0 /\ Fault # "skip" THEN "retry" ELSE "empty"
         /\ UNCHANGED <<arrived, read>>

\* A sole reader can get a positive short read. After that, the regular
\* parser owns any suffix. There is no second idle retirement while active.
Receive == /\ phase = "retry"
           /\ read' \in 1..arrived
           /\ phase' = IF read' = 2 THEN "complete" ELSE "partial"
           /\ UNCHANGED <<arrived, sampled>>
Suffix == /\ phase = "partial" /\ arrived = 2
          /\ read' = 2 /\ phase' = "complete"
          /\ UNCHANGED <<arrived, sampled>>
Step(a, b) == /\ phase = a /\ phase' = b /\ UNCHANGED <<arrived, sampled, read>>
\* The existing head deadline may interrupt either read. The listener
\* keeps accepting throughout. Graceful server stop is outside this model.
Abort == Step("retry", "aborted") \/ Step("partial", "aborted")
Shutdown == /\ phase = "empty" /\ phase' = "shutdown" /\ UNCHANGED <<arrived, sampled, read>>
Respond == Step("complete", "nextIdle")
\* Collapse a fresh eligible idle interval and uncontested retirement.
Release == \E p \in {"nextIdle", "shutdown", "aborted"} : Step(p, "released")
ServeWaiter == Step("released", "served")

Work == Arrive \/ Check \/ Receive \/ Suffix \/ Abort \/ Shutdown \/ Respond \/ Release \/ ServeWaiter
Next == Work \/ (phase = "served" /\ UNCHANGED vars)
\* Every nonstuttering action advances a finite phase or increases arrival.
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)

QueuedSurvives == sampled > 0 => phase \notin {"empty", "shutdown"}
ExactReply == phase \in {"complete", "nextIdle"} => read = 2 /\ arrived = 2
Outcome == (sampled > 0 /\ phase = "retry") ~> (phase \in {"nextIdle", "aborted"})
Progress == <>(phase = "served")
\* Stronger claim deliberately fails for Check(empty), Arrive(GET), Shutdown.
FinalGap == ~(phase = "shutdown" /\ arrived = 2)
========================================================================
