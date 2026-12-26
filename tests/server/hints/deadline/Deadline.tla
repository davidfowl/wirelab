----------------------------- MODULE Deadline -----------------------------
EXTENDS Naturals, Sequences
CONSTANT Reset, Buffered
VARIABLES sent, forwarded, pc, cost, elapsed, origin, wire, proxy, client
vars == <<sent, forwarded, pc, cost, elapsed, origin, wire, proxy, client>>

\* Two GETs submitted together. Request and response relays are FIFO.
\* Events are whole messages, with the two finals tagged by request.
\* Only callback work and final generation consume time. Successful I/O
\* is instantaneous. The successor has a fresh, uncontested budget.
Limit == 3
Init == /\ sent = 0 /\ forwarded = 0 /\ pc = "idle"
        /\ cost \in 1..3 /\ elapsed = 0 /\ origin = 0
        /\ wire = <<>> /\ proxy = <<>> /\ client = <<>>

Pipeline == /\ sent = 0 /\ sent' = 2
            /\ UNCHANGED <<forwarded, pc, cost, elapsed, origin, wire, proxy, client>>
ForwardRequest == /\ forwarded < sent /\ pc # "expired"
                  /\ forwarded' = forwarded + 1
                  /\ UNCHANGED <<sent, pc, cost, elapsed, origin, wire, proxy, client>>

WriteHint == /\ pc = "idle" /\ forwarded >= 1
             /\ (~Buffered \/ forwarded = 2)
             /\ pc' = "hint" /\ wire' = Append(wire, "103")
             /\ UNCHANGED <<sent, forwarded, cost, elapsed, origin, proxy, client>>
FlushHint == /\ pc = "hint" /\ pc' = "flushed"
             /\ UNCHANGED <<sent, forwarded, cost, elapsed, origin, wire, proxy, client>>
Callback == /\ pc = "flushed" /\ pc' = "returned"
            /\ elapsed' = elapsed + 1
            /\ origin' = IF Reset THEN elapsed + 1 ELSE origin
            /\ UNCHANGED <<sent, forwarded, cost, wire, proxy, client>>
Generate == /\ pc = "returned" /\ pc' = "ready"
            /\ elapsed' = elapsed + cost
            /\ UNCHANGED <<sent, forwarded, cost, origin, wire, proxy, client>>
WriteFinal == /\ pc = "ready" /\ elapsed < origin + Limit
              /\ pc' = "first" /\ wire' = Append(wire, "200-1")
              /\ UNCHANGED <<sent, forwarded, cost, elapsed, origin, proxy, client>>
Timeout == /\ pc = "ready" /\ elapsed >= origin + Limit
           /\ pc' = "expired" /\ wire' = Append(wire, "EOF")
           /\ UNCHANGED <<sent, forwarded, cost, elapsed, origin, proxy, client>>
Successor == /\ pc = "first" /\ forwarded = 2 /\ pc' = "second"
             /\ UNCHANGED <<sent, forwarded, cost, elapsed, origin, wire, proxy, client>>
WriteSecond == /\ pc = "second" /\ pc' = "done"
               /\ wire' = Append(Append(wire, "200-2"), "EOF")
               /\ UNCHANGED <<sent, forwarded, cost, elapsed, origin, proxy, client>>

\* A flushed hint may be forwarded and consumed before or after the callback.
Relay == /\ pc # "hint" /\ Len(proxy) < Len(wire)
         /\ proxy' = Append(proxy, wire[Len(proxy) + 1])
         /\ UNCHANGED <<sent, forwarded, pc, cost, elapsed, origin, wire, client>>
Receive == /\ Len(client) < Len(proxy)
           /\ client' = Append(client, proxy[Len(client) + 1])
           /\ UNCHANGED <<sent, forwarded, pc, cost, elapsed, origin, wire, proxy>>

Done == pc \in {"expired", "done"} /\ client = wire
Work == Pipeline \/ ForwardRequest \/ WriteHint \/ FlushHint \/ Callback
        \/ Generate \/ WriteFinal \/ Timeout \/ Successor \/ WriteSecond \/ Relay \/ Receive
Next == Work \/ (Done /\ UNCHANGED vars)
\* Bounded, advancing actions. Weak fairness excludes infinite idling.
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)

NoLateWrite == (\E i \in DOMAIN wire : wire[i] = "200-1") => elapsed < Limit
SuccessorOrder == pc \in {"second", "done"} =>
                   forwarded = 2 /\ elapsed < Limit /\ wire[2] = "200-1"
Prefix(a, b) == Len(a) <= Len(b) /\ a = SubSeq(b, 1, Len(a))
ActorOrder == /\ forwarded <= sent /\ sent \in {0, 2}
              /\ (pc # "idle" => forwarded >= 1 /\ wire[1] = "103")
              /\ (pc = "hint" => proxy = <<>>)
              /\ Prefix(client, proxy) /\ Prefix(proxy, wire)
              /\ elapsed = CASE pc \in {"idle", "hint", "flushed"} -> 0
                              [] pc = "returned" -> 1
                              [] OTHER -> 1 + cost
Exact == Done => client = IF 1 + cost >= Limit THEN <<"103", "EOF">>
                          ELSE <<"103", "200-1", "200-2", "EOF">>
Progress == <>Done
=============================================================================
