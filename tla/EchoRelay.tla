-------------------------- MODULE EchoRelay --------------------------
EXTENDS Naturals, Sequences
CONSTANT Fault
VARIABLES policy, sent, forwarded, echoed, received, fin, closed
vars == <<policy, sent, forwarded, echoed, received, fin, closed>>

\* Both hops already switched. One-way EOF can end either the entire
\* relay (after draining the send queue), or just the forward path.
Data == <<0, 255>>
N == Len(Data)
Init == /\ policy \in {"both", "half"}
        /\ sent = 0 /\ forwarded = 0 /\ echoed = 0 /\ received = <<>>
        /\ fin = FALSE /\ closed = FALSE

Send == /\ sent < N /\ sent' \in (sent+1)..N
        /\ UNCHANGED <<policy, forwarded, echoed, received, fin, closed>>
Forward == /\ forwarded < sent /\ forwarded' \in (forwarded+1)..sent
           /\ UNCHANGED <<policy, sent, echoed, received, fin, closed>>
Echo == /\ forwarded > echoed /\ (Fault # "wait" \/ fin)
        /\ echoed' \in (echoed+1)..forwarded
        /\ UNCHANGED <<policy, sent, forwarded, received, fin, closed>>
Receive == /\ Len(received) < echoed
           /\ received' = Append(received, IF Fault = "repeat" THEN Data[1]
                                          ELSE Data[Len(received)+1])
           /\ UNCHANGED <<policy, sent, forwarded, echoed, fin, closed>>
Finish == /\ ~fin /\ sent = N
          /\ Len(received) >= CASE Fault = "early" -> 0
                                [] Fault = "short" -> N-1
                                [] OTHER -> N
          /\ fin' = TRUE
          /\ UNCHANGED <<policy, sent, forwarded, echoed, received, closed>>
Close == /\ fin /\ forwarded = N
         /\ policy = "both" \/ Len(received) = N
         /\ closed' = TRUE
         /\ UNCHANGED <<policy, sent, forwarded, echoed, received, fin>>
Work == ~closed /\ (Send \/ Forward \/ Echo \/ Receive \/ Finish \/ Close)
Next == Work \/ (closed /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)
Order == Len(received) <= echoed /\ echoed <= forwarded /\ forwarded <= sent /\ sent <= N
Exact == closed => received = Data
Progress == <>closed
======================================================================
