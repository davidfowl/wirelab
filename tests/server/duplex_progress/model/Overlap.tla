---------------------------- MODULE Overlap ----------------------------
EXTENDS Naturals, Sequences
CONSTANTS Units, Up, Down, Mode
VARIABLES sent, drained, written, received, upload, response
vars == <<sent, drained, written, received, upload, response>>

\* The request head has arrived. Unit IDs are one-based within each body.
\* The response FIFO also carries a separate terminal chunk.
Last == Units + 1
Init == /\ sent = 0 /\ drained = 0 /\ written = 0 /\ received = 0
        /\ upload = <<>> /\ response = <<>>

\* The client reads one response unit before sending the body. It will
\* not read another until all its upload writes have returned.
Send == /\ received > 0 /\ sent < Units /\ Len(upload) < Up
        /\ sent' = sent + 1 /\ upload' = Append(upload, sent + 1)
        /\ UNCHANGED <<drained, written, received, response>>
Receive == /\ received = 0 \/ sent = Units
           /\ response # <<>>
           /\ received' = Head(response) /\ response' = Tail(response)
           /\ UNCHANGED <<sent, drained, written, upload>>

\* The server can advance either direction, even if the other is full.
\* Serial controls defer one direction until the other body is complete.
Drain == /\ Mode # "writeFirst" \/ written >= Units
         /\ upload # <<>>
         /\ drained' = Head(upload) /\ upload' = Tail(upload)
         /\ UNCHANGED <<sent, written, received, response>>
Write == /\ Mode # "readFirst" \/ drained = Units
         /\ Len(response) < Down /\ written < Last
         /\ written < Units \/ drained = Units \/ Mode = "early"
         /\ written' = written + 1 /\ response' = Append(response, written + 1)
         /\ UNCHANGED <<sent, drained, received, upload>>

Done == /\ drained = Units /\ received = Last
        /\ upload = <<>> /\ response = <<>>
Work == Send \/ Receive \/ Drain \/ Write
Next == Work \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)

\* Remaining IDs must be precisely the contiguous suffix still in flight.
Flight(first, last) == [i \in 1..(last - first) |-> first + i]
FIFO == /\ drained <= sent /\ sent <= Units /\ Len(upload) <= Up
        /\ received <= written /\ written <= Last /\ Len(response) <= Down
        /\ upload = Flight(drained, sent) /\ response = Flight(received, written)
Boundary == written = Last => drained = Units
Progress == <>Done
========================================================================
