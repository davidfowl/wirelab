----------------------- MODULE ContinuePipeline -----------------------
EXTENDS Naturals, Sequences
CONSTANT Fault

VARIABLES encoding, expect, app, queued, delivered, consumed, stage, wire, seen
scenario == <<encoding, expect, app>>
request == <<queued, delivered, consumed>>
reply == <<stage, wire, seen>>
vars == <<scenario, request, reply>>

\* Count the POST head as one unit, then every encoded body byte, then
\* the complete closing GET as one unit. Both bodies decode to a NUL b.
\* The chunks occupy 6 + 7 + 5 bytes, including the final empty line.
BodyEnd == 1 + (IF encoding = "fixed" THEN 3 ELSE 18)
RequestEnd == BodyEnd + 1
Grant == <<"100 status", "end of 100">>
Echo == "200 echo"
Expected == (IF expect THEN Grant ELSE <<>>) \o
            <<Echo, IF app = "fixture" THEN "200 health" ELSE "404 missing", "EOF">>

Init ==
    /\ encoding \in {"fixed", "chunked"} /\ expect \in BOOLEAN
    /\ app \in {"fixture", "hello"}
    /\ queued = 0 /\ delivered = 0 /\ consumed = 0
    /\ stage = "head" /\ wire = <<>> /\ seen = 0

\* The client queues the successor with the upload, without waiting for
\* the first final response. A prefix of the interim head is insufficient.
Start ==
    /\ queued = 0
    /\ queued' = IF expect THEN 1 ELSE RequestEnd
    /\ UNCHANGED <<delivered, consumed, reply>>
Upload ==
    /\ queued = 1
    /\ seen >= (IF Fault = "partial" THEN 1 ELSE 2)
    /\ queued' = RequestEnd
    /\ UNCHANGED <<delivered, consumed, reply>>
Deliver ==
    /\ delivered < queued
    /\ delivered' \in (delivered + 1)..queued
    /\ UNCHANGED <<queued, consumed, reply>>

ReadHead ==
    /\ stage = "head" /\ delivered >= 1
    /\ consumed' = 1
    /\ stage' = IF expect THEN "grant" ELSE "body"
    /\ UNCHANGED <<queued, delivered, wire, seen>>
Emit(part, next) ==
    /\ stage' = next /\ wire' = wire \o part
    /\ UNCHANGED <<request, seen>>
Continue ==
    /\ stage = "grant"
    /\ Fault # "wait" \/ delivered > 1
    /\ Emit(<<"100 status">>, "blank")
FinishGrant ==
    /\ stage = "blank"
    /\ Emit(IF Fault = "duplicate" THEN <<"end of 100">> \o Grant
            ELSE <<"end of 100">>, "body")
ReadBody ==
    /\ stage = "body" /\ consumed < BodyEnd /\ consumed < delivered
    /\ consumed' = consumed + 1
    /\ UNCHANGED <<queued, delivered, reply>>
PostReply ==
    /\ stage = "body"
    /\ consumed = BodyEnd \/ (Fault = "short" /\ consumed + 1 = BodyEnd)
    /\ Emit(<<Echo>>, "get")
ReadGet ==
    /\ stage = "get" /\ delivered = RequestEnd
    /\ consumed' = RequestEnd /\ stage' = "reply"
    /\ UNCHANGED <<queued, delivered, wire, seen>>
GetReply ==
    /\ stage = "reply"
    /\ LET fixture == (app = "fixture") # (Fault = "substitute")
       IN Emit(<<IF fixture THEN "200 health" ELSE "404 missing">>, "close")
Close ==
    /\ stage = "close" \/ (Fault = "earlyEOF" /\ stage = "reply")
    /\ Emit(<<"EOF">>, "closed")
Observe ==
    /\ seen < Len(wire)
    /\ seen' = seen + 1
    /\ UNCHANGED <<request, stage, wire>>

Done == stage = "closed" /\ seen = Len(wire)
Work ==
    /\ UNCHANGED scenario
    /\ Start \/ Upload \/ Deliver \/ ReadHead \/ Continue \/ FinishGrant \/ ReadBody
       \/ PostReply \/ ReadGet \/ GetReply \/ Close \/ Observe
Next == Work \/ (Done /\ UNCHANGED vars)
\* Each work step moves forward in a finite sequence, so weak fairness
\* of the disjunction rules out indefinite stuttering before completion.
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)

FIFO == consumed <= delivered /\ delivered <= queued /\ queued <= RequestEnd
        /\ seen <= Len(wire)
Granted == expect /\ queued > 1 => seen >= 2 /\ SubSeq(wire, 1, 2) = Grant
Boundary == (\E i \in 1..Len(wire) : wire[i] = Echo) => consumed >= BodyEnd
Ordered == /\ seen <= Len(Expected)
           /\ SubSeq(wire, 1, seen) = SubSeq(Expected, 1, seen)
           /\ (Done => wire = Expected /\ consumed = RequestEnd)
Progress == <>Done
======================================================================
