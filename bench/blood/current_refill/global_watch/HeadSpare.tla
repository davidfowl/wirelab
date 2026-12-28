---------------------------- MODULE HeadSpare ----------------------------
EXTENDS Naturals, Sequences
CONSTANT Mode
VARIABLES kind, capacity, phase, other, heap, spare, parked, caps, calls
vars == <<kind, capacity, phase, other, heap, spare, parked, caps, calls>>

\* One complete buffered head on worker 1, followed by body bytes.
\* Tokens 1,2 form the head. 3 is consumed. On an upload pause no
\* bytes remain. On an output pause the remaining pipeline is 4,5.
\* The parser boundary is computed BEFORE body consumption. SessionHead
\* and the body's cursor are assumed correct; these are abstract chunks.
Header == <<1,2>>
AfterParse == IF kind = "upload" THEN <<3>> ELSE <<3,4>>
Current == IF kind = "upload" THEN <<>> ELSE <<4,5>>
Expected == Header \o Current
Limit == 512

\* Worker 1 backed up rx into buffer 1 before parsing. The visit's
\* buffer 2 is empty after moving out rx. Worker 2 owns buffer 3.
\* capacity is the first backup's capacity at the park decision.
\* A call counts handling the request, not reparsing the preserved head.
Init == /\ kind \in {"upload", "output"}
        /\ phase = "parsed" /\ other = "ready"
        /\ heap = <<Header \o AfterParse, <<>>, <<>>>>
        /\ capacity \in {511,512,513}
        /\ spare = 1 /\ parked = 0 /\ caps = <<capacity,0>> /\ calls = 0

\* keep_request for upload or output. Truncate first, then copy only
\* that prefix or move the backup. Append the CURRENT unread tail.
\* Include finish_head before exposing the guest to worker 2.
Park ==
    LET taken == Len(heap[spare]) - Len(AfterParse)
        head == IF Mode = "whole" THEN heap[spare] ELSE SubSeq(heap[spare], 1, taken)
        tail == IF Mode = "old" THEN AfterParse ELSE Current
        copy == IF Mode = "strict" THEN caps[1] < Limit ELSE caps[1] <= Limit
        kept == IF copy THEN heap[2] \o head ELSE head
    IN /\ phase = "parsed"
       /\ phase' = "parked" /\ parked' = IF copy THEN 2 ELSE 1
       /\ heap' = [i \in 1..3 |-> IF i = parked' THEN kept \o tail ELSE <<>>]
       /\ spare' = IF copy \/ Mode = "alias" THEN 1 ELSE 2
       /\ caps' = IF copy THEN caps ELSE <<0,0>>
       /\ calls' = IF kind = "output" THEN 1 ELSE 0
       /\ UNCHANGED <<kind, capacity, other>>

\* The next owner of worker 1 can run before, during or after the
\* original request resumes on worker 2. Only model the capacity edge.
StartOther ==
    /\ phase # "parsed" /\ other = "ready" /\ other' = "running"
    /\ heap' = [heap EXCEPT ![spare] = <<9>>]
    /\ \E n \in {512,513}: caps' = [caps EXCEPT ![1] = n]
    /\ UNCHANGED <<kind, capacity, phase, spare, parked, calls>>

Resuming == phase \in {"resuming", "after reuse"}
Resume ==
    LET source == IF Mode = "borrow" /\ other = "running" THEN spare ELSE parked
        repeat == kind = "output" /\ Mode = "replay"
    IN /\ phase = "parked"
       /\ phase' = IF other \in {"normal", "error"} THEN "after reuse" ELSE "resuming"
       /\ heap' = [heap EXCEPT ![3] = heap[source], ![parked] = <<>>]
       /\ parked' = 0
       /\ calls' = IF repeat \/ kind = "upload" THEN calls + 1 ELSE calls
       /\ \E n \in {512,513}: caps' = [caps EXCEPT ![2] = n]
       /\ UNCHANGED <<kind, capacity, other, spare>>

\* Buffer cleanup after a normal or failed visit. A capacity limit on
\* the returned spare places no bound on parked or live request storage.
Finish(i,status) ==
    LET ptr == IF i = 1 THEN spare ELSE 3
        drop == caps[i] > Limit /\ Mode # "large"
        dirty == (status = "normal" /\ Mode = "dirty")
                 \/ (status = "error" /\ Mode = "error")
    IN /\ IF i = 1 THEN other = "running" ELSE Resuming
       /\ other' = IF i = 1 THEN status ELSE other
       /\ phase' = IF i = 2 THEN "done" ELSE phase
       /\ heap' = [heap EXCEPT ![ptr] = IF dirty /\ ~drop THEN @ ELSE <<>>]
       /\ caps' = [caps EXCEPT ![i] = IF drop THEN 0 ELSE @]
       /\ UNCHANGED <<kind, capacity, spare, parked, calls>>

Next == Park \/ StartOther \/ Resume
        \/ (\E i \in 1..2, status \in {"normal","error"}: Finish(i,status))
        \/ (phase = "done" /\ other \in {"normal","error"} /\ UNCHANGED vars)

Clean(i,ptr) == caps[i] <= Limit /\ heap[ptr] = <<>>
Goal ==
    /\ (phase = "parked" => spare # parked /\ heap[parked] = Expected
                           /\ (parked = 2) = (capacity <= Limit))
    /\ (phase = "parked" /\ other = "ready" =>
            caps[1] = (IF capacity <= Limit THEN capacity ELSE 0))
    /\ (phase # "parked" => parked = 0)
    /\ (Resuming => heap[3] = Expected)
    /\ (Resuming \/ phase = "done" => calls = 1)
    /\ (phase # "parsed" /\ other # "running" => Clean(1,spare))
    /\ (~Resuming => Clean(2,3))
    \* Witnesses for both handoffs, overlapping visits and cleanup.
    /\ (Mode = "upload" => ~(kind = "upload" /\ capacity = 512 /\ phase = "after reuse" /\ other = "normal"))
    /\ (Mode = "output" => ~(kind = "output" /\ capacity = 513 /\ phase = "after reuse" /\ other = "error"))
    /\ (Mode = "overlap" => ~(Resuming /\ other = "running"))
    /\ (Mode = "edge" => ~(phase = "done" /\ other = "normal" /\ caps = <<512,0>>))
===========================================================================
