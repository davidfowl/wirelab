------------------------ MODULE DuplexResponse ------------------------
EXTENDS Naturals
CONSTANT Fault
VARIABLES last, limit, closing, mode, canCancel, sent, forwarded, read,
          written, flushed, relayed, seen, producer, leases, outcome
setup == <<last, limit, closing, mode, canCancel>>
upload == <<sent, forwarded, read>>
reply == <<written, flushed, relayed, seen>>
server == <<producer, leases, outcome>>
vars == <<setup, upload, reply, server>>

\* Start after one request head and any Continue. Two data units, then
\* (for chunks) last-chunk, trailer and final CRLF. A shorter limit is EOF.
\* "prefix" models Loopback.cs. The handler consumes one unit before
\* returning the producer. "early" returns from the producer after its
\* first flush. "head" waits for the response head before sending data.
\* In all three the client withholds its suffix until it gets a chunk.
\* "eager" allows the two streams to advance independently.
Init == /\ last \in {2,5} /\ limit \in 1..last
        /\ mode \in {"prefix","early","head","eager"}
        /\ closing \in BOOLEAN /\ canCancel \in BOOLEAN
        /\ sent = 0 /\ forwarded = 0 /\ read = 0
        /\ written = 0 /\ flushed = 0 /\ relayed = 0 /\ seen = 0
        /\ producer = "running" /\ leases = {"reader","writer"} /\ outcome = "pending"

Prefix == mode \in {"prefix","early"}
Client == /\ sent < limit
          /\ mode = "eager" \/ (IF sent = 0 THEN Prefix \/ seen >= 1 ELSE seen >= 2)
          /\ sent' = sent + 1
          /\ UNCHANGED <<forwarded,read,reply,server>>
Forward == /\ forwarded < sent /\ forwarded' = forwarded + 1
           /\ UNCHANGED <<sent,read,reply,server>>
Consume == /\ read < forwarded /\ ((Prefix /\ read = 0) \/ (mode # "early" /\ flushed >= 1))
           /\ read' = read + 1
           /\ UNCHANGED <<sent,forwarded,reply,server>>

\* Head and first response chunk. A successful buffered write can remain
\* invisible to the proxy indefinitely. Only flushing guarantees visibility.
Write == /\ written = flushed /\ ((written = 0 /\ ~Prefix) \/ (written < 2 /\ read > 0))
         /\ written' = written + 1
         /\ UNCHANGED <<upload,flushed,relayed,seen,server>>
Flush == /\ flushed < written /\ flushed' = written
         /\ UNCHANGED <<upload,written,relayed,seen,server>>
Visible == CASE Fault = "head" /\ flushed = 1 -> 0
             [] Fault = "chunk" /\ flushed = 2 -> 1
             [] OTHER -> flushed
Relay == /\ relayed < Visible /\ relayed' = relayed + 1
         /\ UNCHANGED <<upload,written,flushed,seen,server>>
Receive == /\ seen < relayed /\ seen' = seen + 1
           /\ UNCHANGED <<upload,written,flushed,relayed,server>>

\* EOF may arrive after the zero chunk but before the trailer terminator.
\* Failure also includes an application exception after a complete upload.
Return == /\ flushed = 2 /\ (mode = "early" \/ read = limit \/ (Fault = "zero" /\ read = 3))
          /\ producer' \in IF read = last \/ (Fault = "zero" /\ read = 3)
                            THEN {"ok","failed"} ELSE {"short"}
          /\ UNCHANGED <<upload,reply,leases,outcome>>
Cancel == /\ canCancel /\ producer # "cancelled" /\ producer' = "cancelled"
          /\ UNCHANGED <<upload,reply,leases,outcome>>
Join == /\ \E handle \in leases : leases' = leases \ {handle}
        /\ UNCHANGED <<upload,reply,producer,outcome>>

\* Successful delivery of the terminal chunk to the transport is one step.
\* The proxy and client can still be behind when the server permits reuse.
Finish == /\ leases = {} \/ Fault = "unjoined"
          /\ IF producer = "ok" \/ (Fault = "ignore" /\ producer = "failed")
                THEN /\ written' = 3 /\ flushed' = 3
                     /\ outcome' = IF closing /\ Fault # "reuse" THEN "close" ELSE "reuse"
                ELSE /\ UNCHANGED <<written,flushed>> /\ outcome' = "abort"
          /\ UNCHANGED <<upload,relayed,seen,producer,leases>>

Done == outcome = "abort" \/ seen = 3
Work == /\ ~Done /\ UNCHANGED setup
        /\ \/ Relay \/ Receive
           \/ /\ outcome = "pending"
              /\ \/ Cancel
                 \/ IF producer = "running"
                       THEN Client \/ Forward \/ Consume \/ Write \/ Flush \/ Return
                       ELSE Join \/ Finish
Next == Work \/ (Done /\ UNCHANGED vars)
\* Reliable FIFO links and cooperative joins. Work advances bounded cursors,
\* returns once, cancels at most once, releases leases or decides once.
\* Weak fairness of combined work suffices. No timers or runtime scheduling.
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)
Order == read <= forwarded /\ forwarded <= sent /\ sent <= limit
         /\ seen <= relayed /\ relayed <= flushed /\ flushed <= written
Boundary == written = 3 => read = last
Success == written = 3 => producer = "ok"
Ownership == outcome # "pending" => leases = {}
Persistence == outcome = "reuse" => ~closing /\ written = 3
Useful == Done /\ producer = "ok" => seen = 3 /\ (~closing => outcome = "reuse")
Progress == <>Done
=======================================================================
