-------------------------- MODULE Recovery --------------------------
EXTENDS Naturals, FiniteSets
CONSTANT Fault
VARIABLES limit, dropped, cleaned, released, admitted, replied, probes, confirmed
vars == <<limit, dropped, cleaned, released, admitted, replied, probes, confirmed>>

Writers == 1..2
Queue == 3..4
\* Leave three slots in play. The other owners stay connected throughout.
\* The reusable peer holds one slot even between probe requests.
Occupied == (limit - 3) + 1 + Cardinality(Writers \ released) + Cardinality(admitted)
Init == /\ limit \in {3, 8, 128}
        /\ dropped = {} /\ cleaned = {} /\ released = {}
        /\ admitted = {} /\ replied = {} /\ probes = 0 /\ confirmed = {}

\* Probe the existing connection before either disconnect, after the first
\* replacement's reply, and again after both replacements have replied.
Probe == /\ probes <= Cardinality(replied)
         /\ probes' = probes + 1
         /\ UNCHANGED <<limit,dropped,cleaned,released,admitted,replied,confirmed>>
Disconnect == /\ probes > Cardinality(dropped)
              /\ \E w \in Writers \ dropped : dropped' = dropped \cup {w}
              /\ UNCHANGED <<limit,cleaned,released,admitted,replied,probes,confirmed>>
Cleanup == /\ \E w \in dropped \ cleaned : cleaned' = cleaned \cup {w}
           /\ UNCHANGED <<limit,dropped,released,admitted,replied,probes,confirmed>>
Release == /\ Fault # "leak"
           /\ \E w \in dropped \ released :
                /\ w \in cleaned \/ Fault = "early"
                /\ released' = released \cup {w}
           /\ UNCHANGED <<limit,dropped,cleaned,admitted,replied,probes,confirmed>>

\* Returning a response leaves that connection in the active set.
Admit == /\ Occupied < limit \/ (Fault = "overbook" /\ replied # {})
         /\ Fault # "serial" \/ released = Writers
         /\ \E p \in Queue \ admitted : admitted' = admitted \cup {p}
         /\ UNCHANGED <<limit,dropped,cleaned,released,replied,probes,confirmed>>
Reply == /\ \E p \in admitted \ replied : replied' = replied \cup {p}
         /\ UNCHANGED <<limit,dropped,cleaned,released,admitted,probes,confirmed>>
Confirm == /\ replied = Queue
           /\ \E p \in replied \ confirmed : confirmed' = confirmed \cup {p}
           /\ UNCHANGED <<limit,dropped,cleaned,released,admitted,replied,probes>>

Done == cleaned = Writers /\ released = Writers /\ probes = 3 /\ confirmed = Queue
Serve == Probe \/ Cleanup \/ Release \/ Admit \/ Reply \/ Confirm
Next == Serve \/ Disconnect \/ (Done /\ UNCHANGED vars)
\* The test driver eventually disconnects one writer at each checkpoint.
\* Server steps are finite and monotone. No stalled reader has to resume.
Spec == Init /\ [][Next]_vars /\ WF_vars(Disconnect) /\ WF_vars(Serve)
Held == released \subseteq cleaned
Bound == Occupied <= limit
Independent == (Occupied < limit /\ admitted # Queue) => ENABLED Admit
Progress == <>Done
=====================================================================
