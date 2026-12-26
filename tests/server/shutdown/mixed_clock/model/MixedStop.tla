--------------------------- MODULE MixedStop ---------------------------
EXTENDS Naturals, Sequences
CONSTANT Hold
VARIABLES expired, cancelled, result, pipe, closed, read, first
vars == <<expired, cancelled, result, pipe, closed, read, first>>

\* Conditional prefix. The adapter is draining. Writers 1 and 3 remain
\* blocked. Transport 2 has accepted all bytes before grace cancellation.
\* The last ResponseDeadline.Check and client read have yet to finish.
Init == /\ expired = FALSE /\ cancelled = FALSE /\ result = "pending" /\ pipe = <<>>
        /\ closed = FALSE /\ read = FALSE /\ first = 0

Expire == /\ first = 0 /\ ~expired /\ expired' = TRUE
          /\ UNCHANGED <<cancelled, result, pipe, closed, read, first>>

\* The shared timer can fire before cancellation reaches writer 2.
CancelTwo == /\ first = 0 /\ expired /\ ~cancelled /\ ~closed /\ cancelled' = TRUE
             /\ UNCHANGED <<expired, result, pipe, closed, read, first>>

Check == /\ first = 0 /\ result = "pending" /\ (Hold # "check" \/ cancelled)
         /\ result' = IF cancelled THEN "interrupted" ELSE "written"
         /\ UNCHANGED <<expired, cancelled, pipe, closed, read, first>>

\* Store the writer ID at the linearization of each complete line.
\* 1 and 3 can only report interruption until the next client resumes.
Reported(i) == \E k \in 1..Len(pipe) : pipe[k] = i
PrintLine(i) ==
    /\ first = 0 /\ ~Reported(i)
    /\ IF i = 2 THEN result # "pending" ELSE expired
    /\ Hold = "none" \/ i = 3 \/ Reported(3)
    /\ pipe' = Append(pipe, i)
    /\ UNCHANGED <<expired, cancelled, result, closed, read, first>>

\* WaitAsync(token) may release the producer wait before ReportAsync.
\* The writer's own buffer lease must still end before close.
Close == /\ first = 0 /\ ~closed /\ result # "pending" /\ (Reported(2) \/ cancelled)
         /\ closed' = TRUE
         /\ UNCHANGED <<expired, cancelled, result, pipe, read, first>>

ReadBody == /\ first = 0 /\ ~read /\ read' = TRUE
            /\ UNCHANGED <<expired, cancelled, result, pipe, closed, first>>

\* read_writer requires the full body and EOF before reading stdout.
Observe == /\ first = 0 /\ read /\ closed /\ pipe # <<>>
           /\ first' = Head(pipe)
           /\ UNCHANGED <<expired, cancelled, result, pipe, closed, read>>

Next == Check \/ Expire \/ CancelTwo \/ Close \/ ReadBody \/ Observe
        \/ (\E i \in 1..3 : PrintLine(i))
        \/ (first # 0 /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Next)

Evidence == /\ (first # 0 => (read /\ closed /\ result # "pending"))
            /\ (first \in {1, 3} => expired)
            /\ (closed /\ ~Reported(2) => cancelled)
            /\ (result = "interrupted" => cancelled)
            /\ (closed /\ ~expired => (result = "written" /\ pipe = <<2>>))
Progress == <>(first # 0)
Controls == /\ (Hold # "none" => first \in {0, 3})
            /\ (Hold = "check" => result # "written")

\* Deliberately overstate the evidence, in opposite directions.
MustFail == first = 3 => result = "interrupted"
MustSucceed == first = 3 => result = "written"
=======================================================================
