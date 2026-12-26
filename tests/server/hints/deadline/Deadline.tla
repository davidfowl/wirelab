----------------------------- MODULE Deadline -----------------------------
EXTENDS Naturals, Sequences
CONSTANT Renew, Delay, Buffered
Stages == {"write", "flush", "callback"}
ASSUME /\ Renew \in Stages \cup {"never"}
       /\ Delay \in Stages \cup {"any"}
VARIABLES sent, forwarded, pc, cost, delay, elapsed, origin, wire, proxy, client
vars == <<sent, forwarded, pc, cost, delay, elapsed, origin, wire, proxy, client>>

\* Two GETs submitted together. Request and response relays are FIFO.
\* Events are whole messages, with the two finals tagged by request.
\* One tick elapses during exactly one early stage. A renewal moves the
\* origin to the end of the named stage, before the next stage starts.
\* Only final generation takes more time. The successor has a fresh budget.
Limit == 3
Init == /\ sent = 0 /\ forwarded = 0 /\ pc = "idle"
        /\ delay \in (IF Delay = "any" THEN Stages ELSE {Delay})
        /\ cost \in 1..3 /\ elapsed = 0 /\ origin = 0
        /\ wire = <<>> /\ proxy = <<>> /\ client = <<>>

Pipeline == /\ sent = 0 /\ sent' = 2
            /\ UNCHANGED <<forwarded, pc, cost, delay, elapsed, origin, wire, proxy, client>>
ForwardRequest == /\ forwarded < sent /\ pc # "expired"
                  /\ forwarded' = forwarded + 1
                  /\ UNCHANGED <<sent, pc, cost, delay, elapsed, origin, wire, proxy, client>>

Charge(stage) == /\ elapsed' = elapsed + (IF delay = stage THEN 1 ELSE 0)
                 /\ origin' = IF Renew = stage THEN elapsed' ELSE origin

WriteHint == /\ pc = "idle" /\ forwarded >= 1
             /\ (~Buffered \/ forwarded = 2)
             /\ pc' = "hint" /\ wire' = Append(wire, "103")
             /\ Charge("write")
             /\ UNCHANGED <<sent, forwarded, cost, delay, proxy, client>>
FlushHint == /\ pc = "hint" /\ pc' = "flushed"
             /\ Charge("flush")
             /\ UNCHANGED <<sent, forwarded, cost, delay, wire, proxy, client>>
Callback == /\ pc = "flushed" /\ pc' = "returned"
            /\ Charge("callback")
            /\ UNCHANGED <<sent, forwarded, cost, delay, wire, proxy, client>>
Generate == /\ pc = "returned" /\ pc' = "ready"
            /\ elapsed' = elapsed + cost
            /\ UNCHANGED <<sent, forwarded, cost, delay, origin, wire, proxy, client>>
WriteFinal == /\ pc = "ready" /\ elapsed < origin + Limit
              /\ pc' = "first" /\ wire' = Append(wire, "200-1")
              /\ UNCHANGED <<sent, forwarded, cost, delay, elapsed, origin, proxy, client>>
Timeout == /\ pc = "ready" /\ elapsed >= origin + Limit
           /\ pc' = "expired" /\ wire' = Append(wire, "EOF")
           /\ UNCHANGED <<sent, forwarded, cost, delay, elapsed, origin, proxy, client>>
Successor == /\ pc = "first" /\ forwarded = 2 /\ pc' = "second"
             /\ UNCHANGED <<sent, forwarded, cost, delay, elapsed, origin, wire, proxy, client>>
WriteSecond == /\ pc = "second" /\ pc' = "done"
               /\ wire' = Append(Append(wire, "200-2"), "EOF")
               /\ UNCHANGED <<sent, forwarded, cost, delay, elapsed, origin, proxy, client>>

\* A flushed hint may be forwarded and consumed before or after the callback.
Relay == /\ pc # "hint" /\ Len(proxy) < Len(wire)
         /\ proxy' = Append(proxy, wire[Len(proxy) + 1])
         /\ UNCHANGED <<sent, forwarded, pc, cost, delay, elapsed, origin, wire, client>>
Receive == /\ Len(client) < Len(proxy)
           /\ client' = Append(client, proxy[Len(client) + 1])
           /\ UNCHANGED <<sent, forwarded, pc, cost, delay, elapsed, origin, wire, proxy>>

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
              /\ elapsed = CASE pc = "idle" -> 0
                              [] pc = "hint" -> IF delay = "write" THEN 1 ELSE 0
                              [] pc = "flushed" -> IF delay = "callback" THEN 0 ELSE 1
                              [] pc = "returned" -> 1
                              [] OTHER -> 1 + cost
Exact == Done => client = IF 1 + cost >= Limit THEN <<"103", "EOF">>
                          ELSE <<"103", "200-1", "200-2", "EOF">>
Progress == <>Done
=============================================================================
