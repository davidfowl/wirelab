----------------------------- MODULE Deadline -----------------------------
EXTENDS Naturals, Sequences, FiniteSets
CONSTANT Renew, Delay, Costs, Buffered
Stages == {"write", "flush", "callback"}
Delays == {d \in SUBSET Stages : Cardinality(d) \in 1..2}
ASSUME /\ Renew \in Stages \cup {"never"}
       /\ Delay \in Delays \cup {{}}
       /\ Costs \subseteq 0..3
VARIABLES sent, forwarded, pc, cost, delay, elapsed, origin, wire, proxy, client
vars == <<sent, forwarded, pc, cost, delay, elapsed, origin, wire, proxy, client>>

\* Two GETs submitted together. Request and response relays are FIFO.
\* Events are whole messages, with the two finals tagged by request.
\* Each of one or two early stages costs a tick. A renewal moves the
\* origin to the end of the named stage, before the next stage starts.
\* Generation includes a zero-cost control for two early ticks.
\* Empty selectors cover every schedule. The successor has a fresh budget.
Limit == 3
Init == /\ sent = 0 /\ forwarded = 0 /\ pc = "idle"
        /\ delay \in (IF Delay = {} THEN Delays ELSE {Delay})
        /\ cost \in (IF Costs = {} THEN (2 - Cardinality(delay))..3 ELSE Costs)
        /\ elapsed = 0 /\ origin = 0
        /\ wire = <<>> /\ proxy = <<>> /\ client = <<>>

Pipeline == /\ sent = 0 /\ sent' = 2
            /\ UNCHANGED <<forwarded, pc, cost, delay, elapsed, origin, wire, proxy, client>>
ForwardRequest == /\ forwarded < sent /\ pc # "expired"
                  /\ forwarded' = forwarded + 1
                  /\ UNCHANGED <<sent, pc, cost, delay, elapsed, origin, wire, proxy, client>>

Charge(stage) == /\ elapsed' = elapsed + (IF stage \in delay THEN 1 ELSE 0)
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
                              [] pc = "hint" -> IF "write" \in delay THEN 1 ELSE 0
                              [] pc = "flushed" -> Cardinality(delay \ {"callback"})
                              [] pc = "returned" -> Cardinality(delay)
                              [] OTHER -> Cardinality(delay) + cost
Exact == Done => client = IF Cardinality(delay) + cost >= Limit THEN <<"103", "EOF">>
                          ELSE <<"103", "200-1", "200-2", "EOF">>
Progress == <>Done
=============================================================================
