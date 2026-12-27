----------------------------- MODULE Reports -----------------------------
EXTENDS Naturals, Sequences
CONSTANT Consume
VARIABLES expired, cancelled, result, closed, stage, pipe, body, pending, lower, seen
host == <<expired, cancelled, result, closed>>
console == <<stage, pipe>>
client == <<body, pending, lower, seen>>
vars == <<host, console, client>>
Writers == 1..3

\* After draining. Transport 2 has accepted the write. The final Check
\* still races cancellation. Writers 1 and 3 have no resumed client.
Init == /\ expired = FALSE /\ cancelled = FALSE /\ result = "pending" /\ closed = FALSE /\ stage = <<0,0,0>> /\ pipe = <<>>
        /\ body = "reading" /\ pending = 0 /\ lower = 0 /\ seen = 0

Expire == /\ ~expired /\ expired' = TRUE
          /\ UNCHANGED <<cancelled, result, closed, console, client>>
Cancel == /\ expired /\ ~cancelled /\ ~closed /\ cancelled' = TRUE
          /\ UNCHANGED <<expired, result, closed, console, client>>
Check == /\ result = "pending" /\ result' = IF cancelled THEN "interrupted" ELSE "written"
         /\ UNCHANGED <<expired, cancelled, closed, console, client>>

\* Normal producer waits for its report. Cancellation can bypass the
\* report after lease release, collapsed into the successful or failed Check.
Close == /\ ~closed /\ result # "pending" /\ (cancelled \/ stage[2] = 4)
         /\ closed' = TRUE /\ UNCHANGED <<expired, cancelled, result, console, client>>

\* Printing, partial bytes, LF queued, returned. Calls may overlap but
\* bytes of one line cannot interleave with bytes of another.
Advance(i) == stage' = [stage EXCEPT ![i] = @ + 1]
Print(i) ==
    /\ UNCHANGED <<host, client>> /\ Advance(i)
    /\ CASE stage[i] = 0 -> (IF i = 2 THEN result # "pending" ELSE expired) /\ pipe' = pipe
         [] stage[i] = 1 -> (\A j \in Writers : stage[j] # 2) /\ pipe' = pipe
         [] stage[i] = 2 -> pipe' = Append(pipe, i)
         [] OTHER -> stage[i] = 3 /\ pipe' = pipe

Width(i) == IF i = 2 /\ result = "written" THEN 10 ELSE 14
Bytes(i, s) == IF stage[i] >= s THEN Width(i) ELSE 0
Total(s) == Bytes(1,s) + Bytes(2,s) + Bytes(3,s)
Prefix == UNION {IF stage[i] = 2 THEN 1..(Width(i)-1) ELSE {} : i \in Writers}

\* One non-consuming FIONREAD at EOF, before any control read. A short
\* body fails the length check and never consumes a report in this prefix.
Sample ==
    /\ closed /\ body = "reading" /\ body' \in {"full","short"}
    /\ \E n \in (IF Prefix = {} THEN {0} ELSE Prefix) :
         pending' = Total(3) + n - (IF Consume /\ Total(4) > 0 THEN 1 ELSE 0)
    /\ lower' = Total(4) /\ UNCHANGED <<host, console, seen>>

Read == /\ body = "full" /\ pipe # <<>> /\ seen' = Head(pipe)
        /\ UNCHANGED <<host, console, body, pending, lower>>

Done == seen # 0 \/ body = "short"
Step == ~Done /\ (Check \/ Expire \/ Cancel \/ Close \/ Sample \/ Read
                   \/ (\E i \in Writers : Print(i)))
Next == Step \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Step)
Progress == <>Done
Evidence == /\ lower <= pending
            /\ (seen # 0 => body = "full" /\ seen = Head(pipe))
            /\ (seen \in {1,3} => expired)
            /\ (closed /\ stage[2] # 4 => cancelled)
            /\ (result = "interrupted" => cancelled)

\* Same EOF, byte count and first line. Neither fixes the final Check result.
Mismatch == body = "full" /\ pending = 14 /\ seen = 3 /\ stage[2] = 0
MustFail == Mismatch => result = "interrupted"
MustSucceed == Mismatch => result = "written"
SuccessVisible == (body = "full" /\ result = "written") => pending > 0
ReturnBeforeRead == seen = 2 => stage[2] = 4
ShortMeansEmpty == body = "short" => pending = 0
===========================================================================
