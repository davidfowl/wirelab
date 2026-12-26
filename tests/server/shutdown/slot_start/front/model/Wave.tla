----------------------------- MODULE Wave -----------------------------
EXTENDS Naturals
CONSTANTS Limit, Fault
VARIABLES n, waiting, decision, gates, stopped, passed, attempted
setup == <<n, waiting>>
vars == <<setup, decision, gates, stopped, passed, attempted>>

\* One-based slots. Each power of two leads the group ending just
\* before the next power. Its gate is named after that leader.
Leaders == {2^j : j \in 0..Limit} \cap (1..n)
Leader(i) == CHOOSE h \in Leaders : h <= i /\ i < 2*h
Slots == 1..waiting

\* Start at the publication boundary. Even with every slot waiting,
\* Task.WhenAll construction can fail, requiring direct rejection.
Init == /\ n \in 1..Limit /\ waiting \in 0..n
        /\ decision = "pending" /\ gates = {} /\ stopped = FALSE
        /\ passed = {} /\ attempted = FALSE

Publish == /\ decision = "pending"
           /\ decision' \in (IF waiting = n THEN {"run", "reject"} ELSE {"reject"})
           /\ gates' = {1}
           /\ UNCHANGED <<setup, stopped, passed, attempted>>

\* Only the launcher iterates the remaining gates on failure.
RejectNext == /\ decision = "reject"
              /\ \E h \in gates : 2*h \in Leaders \ gates /\ gates' = gates \cup {2*h}
              /\ UNCHANGED <<setup, decision, stopped, passed, attempted>>

\* On success each leader publishes before entering the accept loop.
NeedsSignal(i) == decision = "run" /\ i \in Leaders /\ 2*i <= n /\ 2*i \notin gates
Skip == Fault = "stopFirst" /\ stopped
Signal(i) == /\ i \in Slots \ passed /\ i \in gates /\ NeedsSignal(i) /\ ~Skip
             /\ gates' = gates \cup {2*i}
             /\ UNCHANGED <<setup, decision, stopped, passed, attempted>>

\* Record the first loop test only. Passing a false gate returns.
Leave(i) == /\ i \in Slots \ passed /\ Leader(i) \in gates /\ (~NeedsSignal(i) \/ Skip)
            /\ passed' = passed \cup {i}
            /\ attempted' = (attempted \/ (~stopped /\ (decision = "run" \/ Fault = "ignoreFalse")))
            /\ UNCHANGED <<setup, decision, gates, stopped>>

Stop == /\ ~stopped /\ stopped' = TRUE
        /\ UNCHANGED <<setup, decision, gates, passed, attempted>>

Done == gates = Leaders /\ passed = Slots
Next == Publish \/ RejectNext \/ Stop
        \/ (\E i \in 1..Limit : Signal(i) \/ Leave(i))
        \/ (Done /\ UNCHANGED vars)

Spec == Init /\ [][Next]_vars /\ WF_vars(Next)
Safe == attempted => (decision = "run" /\ waiting = n)
Progress == <>Done
=======================================================================
