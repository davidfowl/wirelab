--------------------------- MODULE ReceiveSpare ---------------------------
EXTENDS Naturals, Sequences
CONSTANT Mode
VARIABLES upload, cap, peak, phase, other, heap, ptr, retained, savedCap
vars == <<upload, cap, peak, phase, other, heap, ptr, retained, savedCap>>

\* A visits worker 1, parks, then migrates to worker 2. B can reuse
\* worker 1 before, during or after the migration. Logical buffer slots
\* ptr[1], ptr[2], ptr[3] denote the workers and A's head respectively.
\* On move, recycle the discarded worker slot as a fresh empty head.
\* Tokens 1,2 are a parsed head, 3 is consumed body, 4 and 5 a new
\* partial request. Upload pauses preserve the original head instead.
Header == <<1,2>>
Initial == IF upload THEN <<1,2,3>> ELSE <<1,2,3,4>>
Unread == IF upload THEN <<>> ELSE <<4,5>>
Expected == IF upload THEN Header ELSE Unread
Limit == 16384
Keep == IF peak > Limit THEN 0 ELSE peak
Init ==
    /\ upload \in BOOLEAN /\ cap \in {512,513} /\ peak \in {16384,16385}
    /\ phase = "ready" /\ other = "idle"
    /\ ptr = <<1,2,3>> /\ heap = <<<<>>, <<>>, Initial>>
    /\ retained = <<0,0>> /\ savedCap = cap

\* Both entries use a representative input capacity cap. The worker
\* finishing capacity peak can differ from it due to intervening reads.
Enter(i) ==
    LET pending == i = 2 /\ upload
        copy == (~pending \/ Mode = "uploadCopy") /\
                (IF Mode = "length" THEN Len(heap[ptr[3]]) ELSE savedCap) <= 512
        source == IF Mode = "borrow" /\ i = 2 /\ other = "busy" THEN ptr[1] ELSE ptr[3]
        p == IF copy THEN ptr ELSE [ptr EXCEPT ![i] = ptr[3], ![3] = ptr[i]]
        bytes == IF copy THEN heap[ptr[i]] \o heap[source] ELSE heap[source]
    IN /\ IF i = 1 THEN phase = "ready" ELSE phase = "parked"
       \* Force the after-error witness to resume only after B failed.
       /\ Mode = "migrate" /\ i = 2 => other = "error"
       /\ phase' = IF i = 1 THEN "active" ELSE "resumed"
       /\ ptr' = p
       /\ heap' = [heap EXCEPT ![p[i]] = bytes,
                    ![p[3]] = IF Mode = "duplicate" /\ copy THEN @ ELSE <<>>]
       /\ savedCap' = IF copy THEN savedCap ELSE 0
       /\ UNCHANGED <<upload, cap, peak, other, retained>>
Park ==
    LET snapshot == heap[ptr[1]]
        replay == IF Mode = "body" THEN snapshot ELSE SubSeq(snapshot,1,2)
        tail == IF Mode = "old" THEN SubSeq(snapshot,3,Len(snapshot)) ELSE Unread
        saved == heap[ptr[3]] \o (IF upload THEN replay ELSE <<>>) \o tail
    IN /\ phase = "active" /\ phase' = "parked"
       /\ heap' = [heap EXCEPT ![ptr[3]] = saved,
                    ![ptr[1]] = IF Mode = "dirty" THEN Unread ELSE <<>>]
       /\ ptr' = IF Mode = "alias" THEN [ptr EXCEPT ![3] = ptr[1]] ELSE ptr
       /\ savedCap' = cap /\ retained' = <<Keep,0>>
       /\ UNCHANGED <<upload, cap, peak, other>>

\* Another guest has a small saved head (9) copied into the spare.
StartB ==
    /\ phase \notin {"ready","active"} /\ other = "idle" /\ other' = "busy"
    /\ heap' = [heap EXCEPT ![ptr[1]] = @ \o <<9>>]
    /\ UNCHANGED <<upload, cap, peak, phase, ptr, retained, savedCap>>
Finish(i,status) ==
    LET clear == status # "error" \/ Mode # "error"
        kept == IF Mode = "large" THEN peak ELSE Keep
    IN /\ IF i = 1 THEN other = "busy" ELSE phase = "resumed"
       /\ phase' = IF i = 2 THEN status ELSE phase
       /\ other' = IF i = 1 THEN status ELSE other
       /\ heap' = [heap EXCEPT ![ptr[i]] = IF clear THEN <<>> ELSE @]
       /\ retained' = [retained EXCEPT ![i] = kept]
       /\ savedCap' = IF i = 2 /\ ~(Mode = "empty" /\ status = "normal")
                      THEN 0 ELSE savedCap
       /\ UNCHANGED <<upload, cap, peak, ptr>>
Done == {"normal","error"}
Next == Enter(1) \/ Park \/ StartB \/ Enter(2)
        \/ (\E i \in 1..2, status \in Done: Finish(i,status))
        \/ (Mode = "migrate" /\ phase = "parked" /\ other = "normal" /\ UNCHANGED vars)
        \/ (phase \in Done /\ other \in Done /\ UNCHANGED vars)

Goal ==
    /\ {ptr[1],ptr[2],ptr[3]} = 1..3
    /\ phase = "active" =>
         /\ heap[ptr[1]] = Initial /\ heap[ptr[3]] = <<>>
         /\ savedCap = (IF cap <= 512 THEN cap ELSE 0)
    /\ phase = "parked" => heap[ptr[3]] = Expected
    /\ phase = "resumed" =>
         /\ heap[ptr[2]] = Expected /\ heap[ptr[3]] = <<>>
         /\ savedCap = (IF ~upload /\ cap <= 512 THEN cap ELSE 0)
    /\ phase \in Done => savedCap = 0 /\ retained[2] = Keep
    /\ phase # "resumed" => heap[ptr[2]] = <<>>
    /\ other = "busy" => heap[ptr[1]] = <<9>>
    /\ phase \notin {"ready","active"} /\ other # "busy" =>
         heap[ptr[1]] = <<>> /\ retained[1] = Keep
    \* Reach a resumed upload after B failed, another prefix during B,
    \* and successful visits on both sides of the retention threshold.
    /\ Mode = "migrate" => ~(phase = "resumed" /\ upload /\ cap = 512 /\ other = "error")
    /\ Mode = "overlap" => ~(phase = "resumed" /\ ~upload /\ cap = 513 /\ other = "busy")
    /\ Mode = "keep" => ~(phase = "normal" /\ other = "normal" /\ peak = Limit)
    /\ Mode = "drop" => ~(phase = "normal" /\ other = "normal" /\ peak > Limit)
===========================================================================
