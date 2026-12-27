---------------------------- MODULE Refill ----------------------------
EXTENDS Naturals
CONSTANT Fault
\* One place, one pass after check_clock. Expose each blocker separately.
Stops == {"stop","retire","handed","guard"}
Blocked == Stops \cup {"full","empty","granted","expired","retry"}
Outcomes == {"noPeer","reject","error","watchError","success"}
VARIABLES before, after, phase, slot, result, retry, table, next, clock,
          grant, pending, wake
vars == <<before,after,phase,slot,result,retry,table,next,clock,grant,pending,wake>>
Min(a,b) == IF a < b THEN a ELSE b

Init ==
    /\ before \in Blocked \cup {"ready"} /\ phase = "start"
    /\ after = "quiet" /\ slot = IF before = "full" THEN "old" ELSE "free"
    /\ grant = (before = "granted") /\ pending = FALSE
    /\ retry = IF before = "retry" THEN 4 ELSE 0
    /\ clock = 1 /\ table \in {5,20} /\ next = table
    /\ result = "none" /\ wake = 0

Reserve ==
    /\ phase = "start"
    /\ LET attempt == slot = "free" /\ before \notin Stops
                      /\ before \notin {"empty","expired"} /\ ~grant
                      /\ (clock >= retry \/ Fault = "retry")
       IN /\ slot' = IF attempt THEN "reserved" ELSE slot
          /\ phase' = IF attempt THEN "accept" ELSE "poll"
    /\ UNCHANGED <<before,after,result,retry,table,next,clock,grant,pending,wake>>

\* A successful guest begins at 2 with a configured four-unit header
\* timeout. At 3 the watch resumes. Only an accept error sets rearm.
Accept ==
    /\ phase = "accept" /\ result' \in Outcomes
    /\ slot' = IF result' = "success" THEN "new"
               ELSE IF Fault = "lost" THEN "lost" ELSE "free"
    /\ retry' = IF result' = "error" THEN 103 ELSE retry
    /\ table' = IF result' = "success" THEN Min(table,6) ELSE table
    /\ phase' = "refresh"
    /\ UNCHANGED <<before,after,next,clock,grant,pending,wake>>

Refresh ==
    /\ phase = "refresh"
    /\ next' = IF Fault = "next" THEN next ELSE table
    /\ clock' = IF Fault = "now" THEN clock ELSE 3
    /\ grant' = (Fault = "early")
    /\ phase' = "ordinary"
    /\ UNCHANGED <<before,after,slot,result,retry,table,pending,wake>>

\* The published seat may differ from the vacancy. An absent marker
\* still blocks a grant while the full listener runs normally.
Ordinary ==
    /\ phase = "ordinary" /\ after' \in (Stops \ {"guard"}) \cup {"quiet","due","events","vacancy"}
    /\ pending' \in BOOLEAN
    /\ grant' = (slot = "free" \/ after' \in {"vacancy","stop","handed"} \/ ~pending')
    /\ phase' = "schedule"
    /\ UNCHANGED <<before,slot,result,retry,table,next,clock,wake>>

Schedule ==
    /\ phase = "schedule"
    /\ LET bypass == slot = "new" /\ grant /\ after \notin Stops
                     /\ after \notin {"vacancy","due"}
                     /\ (after # "events" \/ Fault = "skip")
           until == IF grant THEN 0 ELSE Min(next,Min(12,clock+10))
       IN /\ phase' = IF bypass THEN "pop" ELSE "poll"
          /\ wake' = IF until > clock THEN 3 + (until-clock) ELSE 3
    /\ UNCHANGED <<before,after,slot,result,retry,table,next,clock,grant,pending>>

Done == phase \in {"pop","poll"}
Step == Reserve \/ Accept \/ Refresh \/ Ordinary \/ Schedule
Spec == Init /\ [][Step \/ (Done /\ UNCHANGED vars)]_vars /\ WF_vars(Step)
Complete == <>Done
Allowed == phase = "accept" => before = "ready"
Restored == result \in Outcomes =>
    slot = (IF result = "success" THEN "new" ELSE "free")
    /\ retry = (IF result = "error" THEN 103 ELSE 0)
NoGrant == phase = "ordinary" => ~grant
Deadline == Done /\ result \in Outcomes => wake <= table
PollRule == Done =>
    (phase = "pop") = (result = "success" /\ after = "quiet" /\ grant)
NoInline == phase # "pop"
=========================================================================
