----------------------------- MODULE Recovery ----------------------------
EXTENDS Reports
CONSTANTS Target, NextWriter
VARIABLES lines, stopped, timeout
tailVars == <<lines, stopped, timeout>>
allVars == <<vars, tailVars>>

Line(i) == CASE i = 1 -> "interrupted 1"
             [] i = 2 -> IF result = "written" THEN "written 2" ELSE "interrupted 2"
             [] i = 3 -> "interrupted 3"
StopLine == "stopped TimedOut 0"
Published == [j \in DOMAIN pipe |-> Line(pipe[j])] \o (IF stopped THEN <<StopLine>> ELSE <<>>)

Start == Init /\ lines = <<>> /\ stopped = FALSE /\ timeout = FALSE
Before == Step /\ UNCHANGED <<stopped, timeout>>
               /\ lines' = IF seen' = 3 THEN <<"interrupted 3">> ELSE <<>>

\* Keep pipe as an append-only history. The reader advances one complete
\* line at a time, without resuming either paused client. ShutdownProbe
\* joins all three reports before printing stop. No successor was admitted.
Join == /\ ~stopped /\ stage = <<4,4,4>> /\ stopped' = TRUE
        /\ UNCHANGED <<vars, lines, timeout>>
ReadMore == /\ Len(lines) < Len(Published)
            /\ lines' = Append(lines, Published[Len(lines)+1])
            /\ UNCHANGED <<vars, stopped, timeout>>
GiveUp == timeout' = TRUE /\ UNCHANGED <<vars, lines, stopped>>

Complete == Len(lines) = 4
Finished == Done /\ (seen # 3 \/ Complete \/ timeout)
Recover == /\ seen = 3 /\ ~Finished
           /\ ((\E i \in Writers : Print(i) /\ UNCHANGED tailVars)
               \/ Join \/ ReadMore \/ GiveUp)
Work == Before \/ Recover
Run == Start /\ [][Work \/ (Finished /\ UNCHANGED allVars)]_allVars /\ WF_allVars(Work)
Terminates == <>Finished

\* Timeout ends the observation at a proper prefix, without a verdict.
PrefixKept == /\ (seen # 3 => lines = <<>>)
              /\ (seen = 3 => /\ Len(lines) \in 1..Len(Published)
                                /\ lines = SubSeq(Published, 1, Len(lines))
                                /\ lines[1] = "interrupted 3")
              /\ (timeout => seen = 3 /\ ~Complete)
Identified == Complete =>
    LET second == IF lines[2] = "interrupted 1" THEN lines[3] ELSE lines[2]
    IN /\ stopped /\ lines[4] = StopLine
       /\ lines[2] = "interrupted 1" \/ lines[3] = "interrupted 1"
       /\ (second = "written 2") = (result = "written")
       /\ (second = "interrupted 2") = (result = "interrupted")

\* Ask TLC for a witness per order and outcome at the same EOF byte count.
Absent == ~(Complete /\ pending = 14 /\ result = Target /\ pipe[2] = NextWriter)
===========================================================================
