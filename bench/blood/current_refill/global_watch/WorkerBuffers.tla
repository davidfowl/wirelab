--------------------------- MODULE WorkerBuffers ---------------------------
EXTENDS Naturals, Sequences
CONSTANT Mode
VARIABLES kind, a, b, w1, w2, saved, wire, calls
vars == <<kind, a, b, w1, w2, saved, wire, calls>>

\* A has parsed head 1,2 and consumed body token 3. Either the upload
\* parks awaiting more input, or a reply stalls after writing 6. Its
\* next prefix 4 has gained 5 since the original receive snapshot.
\* B reuses all three worker-1 buffers. A resumes on worker 2.
Upload == kind = "upload"
Buffers(rx,backup,tx) == [rx |-> rx, backup |-> backup, tx |-> tx]
Empty == Buffers(<<>>,<<>>,<<>>)
Other == Buffers(<<9>>,<<8,9>>,<<10,11>>)
TailBytes == IF Upload THEN <<>> ELSE <<4,5>>
Reply == <<6,7,8>>
Initial == Buffers(TailBytes, IF Upload THEN <<1,2,3>> ELSE <<1,2,3,4>>,
                   IF Upload THEN <<>> ELSE Reply)
Pending == [head |-> <<1,2>> \o TailBytes, deadline |-> 17,
            body |-> IF Upload THEN <<3>> ELSE <<>>,
            reply |-> IF Upload THEN <<>> ELSE Reply, sent |-> IF Upload THEN 0 ELSE 1]

Init == /\ kind \in {"upload","output"} /\ a = "serving" /\ b = "idle"
        /\ w1 = Initial /\ w2 = Empty /\ saved = [head |-> <<>>]
        /\ wire = IF Upload THEN <<>> ELSE <<6>>
        /\ calls = IF Upload THEN 0 ELSE 1

\* keep_request transfers only the parsed prefix and current unread
\* tail. Move or independent copy have the same logical byte effect.
Park ==
    LET n == IF Mode = "body" THEN 3 ELSE 2
        prefix == SubSeq(w1.backup,1,n)
        replay == prefix \o (IF Mode = "omit" THEN <<>> ELSE w1.rx)
    IN /\ a = "serving" /\ a' = "parked"
       /\ saved' = [head |-> replay, deadline |-> IF Mode = "reset" THEN 18 ELSE 17,
                    body |-> IF Upload THEN <<3>> ELSE <<>>, reply |-> w1.tx,
                    sent |-> Len(wire)]
       /\ w1' = IF Mode = "dirty" THEN w1 ELSE Empty
       /\ UNCHANGED <<kind, b, w2, wire, calls>>

\* A bad alias is exposed by overwriting one worker slot after return.
StartB ==
    /\ a # "serving" /\ b = "idle" /\ b' = "busy" /\ w1' = Other
    /\ saved' = CASE Mode = "backup" /\ a = "parked" -> [saved EXCEPT !.head = Other.backup]
                  [] Mode = "rx" /\ a = "parked" /\ ~Upload ->
                        [saved EXCEPT !.head = <<1,2>> \o Other.rx]
                  [] Mode = "tx" /\ a = "parked" /\ ~Upload -> [saved EXCEPT !.reply = Other.tx]
                  [] OTHER -> saved
    /\ UNCHANGED <<kind, a, w2, wire, calls>>
FinishB(status) ==
    /\ b = "busy" /\ b' = status
    /\ w1' = IF Mode = "error" /\ status = "failed" THEN w1 ELSE Empty
    /\ UNCHANGED <<kind, a, w2, saved, wire, calls>>

\* saved remains A's continuation while its head moves to worker 2.
Resume ==
    /\ a = "parked" /\ a' = "replay"
    /\ w2' = Buffers(saved.head,saved.head,<<>>)
    /\ saved' = [saved EXCEPT !.head = <<>>]
    /\ UNCHANGED <<kind, b, w1, wire, calls>>
FinishA ==
    LET offset == IF Mode = "restart" THEN 0 ELSE saved.sent
    IN /\ a = "replay" /\ a' = "done"
       /\ calls' = IF Upload \/ Mode = "again" THEN calls+1 ELSE calls
       /\ wire' = IF Upload THEN Reply ELSE wire \o SubSeq(saved.reply,offset+1,Len(saved.reply))
       /\ saved' = [head |-> <<>>] /\ w2' = Empty
       /\ UNCHANGED <<kind, b, w1>>
Next == Park \/ StartB \/ Resume \/ FinishA \/ (\E s \in {"ok","failed"}: FinishB(s))
        \/ UNCHANGED vars

Goal ==
    /\ (a # "serving" => w1 = (IF b = "busy" THEN Other ELSE Empty))
    /\ (a = "parked" => saved = Pending)
    /\ (a = "replay" => saved = [Pending EXCEPT !.head = <<>>] /\
        w2 = Buffers(Pending.head,Pending.head,<<>>))
    /\ (a # "replay" => w2 = Empty)
    /\ (a = "done" => wire = Reply /\ calls = 1)
    /\ (Mode = "overlap" => ~(~Upload /\ a = "replay" /\ b = "busy"))
    /\ (Mode = "after" => ~(Upload /\ a = "parked" /\ b = "failed"))
    /\ (Mode = "complete" => ~(~Upload /\ a = "done" /\ b = "ok"))
=============================================================================
