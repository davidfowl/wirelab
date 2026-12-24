-------------------------- MODULE Reframe --------------------------
EXTENDS Naturals, Sequences
CONSTANT Fault
VARIABLES n, src, dst, sent, read, data, wire, consumed, body, done
vars == <<n,src,dst,sent,read,data,wire,consumed,body,done>>
\* Abstract tokens. 1 and 2 denote distinct data bytes, 0 ends chunked
\* coding (including trailers), 9 is the following request head.
Input == SubSeq(<<1,2>>,1,n) \o (IF src = "chunks" THEN <<0,9>> ELSE <<9>>)
Init == /\ n \in 0..2 /\ src \in {"fixed","chunks"} /\ dst \in {"fixed","chunks"}
        /\ sent = 0 /\ read = 0 /\ data = <<>> /\ wire = <<>>
        /\ consumed = 0 /\ body = <<>> /\ done = FALSE
Send == /\ sent < Len(Input) /\ sent' \in (sent+1)..Len(Input)
        /\ UNCHANGED <<n,src,dst,read,data,wire,consumed,body,done>>
Decode == /\ read < sent /\ read' = read+1
          /\ data' = IF (IF src = "fixed" THEN read < n ELSE Input[read+1] \in {1,2})
                     THEN Append(data,Input[read+1]) ELSE data
          /\ UNCHANGED <<n,src,dst,sent,wire,consumed,body,done>>
Output == (IF Fault = "swap" /\ Len(data) = 2 THEN <<data[2],data[1]>> ELSE data)
          \o (IF dst = "chunks" /\ Fault # "omit" THEN <<0>> ELSE <<>>)
          \o (IF Fault = "duplicate" THEN <<9,9>> ELSE <<9>>)
Encode == /\ read = Len(Input) /\ Len(wire) < Len(Output)
          /\ wire' = SubSeq(Output,1,Len(wire)+1)
          /\ UNCHANGED <<n,src,dst,sent,read,data,consumed,body,done>>
Receive ==
    LET x == wire[consumed+1]
        length == IF Fault = "length" THEN n+1 ELSE n
        payload == IF dst = "fixed" THEN consumed < length
                   ELSE consumed = Len(body) /\ x # 0
    IN /\ consumed < Len(wire) /\ ~done
       /\ consumed' = consumed+1
       /\ body' = IF payload THEN Append(body,x) ELSE body
       /\ done' = (~payload /\ x = 9)
       /\ UNCHANGED <<n,src,dst,sent,read,data,wire>>
Complete == done /\ wire = Output
Work == Send \/ Decode \/ Encode \/ Receive
Next == Work \/ (Complete /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)
Boundary == 9 \notin {body[i] : i \in 1..Len(body)}
Count == done => Len(body) = n
Content == done => body = SubSeq(<<1,2>>,1,n)
Suffix == done => consumed = Len(wire)
Completion == <>Complete
====================================================================
