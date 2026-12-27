--------------------------- MODULE SocketWatch ---------------------------
EXTENDS Naturals
CONSTANTS Conns, Sends, Fault
\* src/csharp/SocketWatch.cs (#295). One thread waits for reports and serves
\* what it finds. A second thread takes the watch if a handler blocks. The
\* kernel reports new bytes once. One action is one kernel call or one
\* atomic step on the connection's state.
VARIABLES unread, report, state, at, holder, found, sent
vars == <<unread, report, state, at, holder, found, sent>>
\* at[c]: "await" nobody runs it, "pool" queued, or its own next step.
Running == {"consume", "try", "handler", "arm"}

Init == /\ unread = [c \in Conns |-> FALSE] /\ report = [c \in Conns |-> FALSE]
        /\ state = [c \in Conns |-> "waiting"] /\ at = [c \in Conns |-> "await"]
        /\ holder = "none" /\ found = {} /\ sent = [c \in Conns |-> 0]

Send(c) == /\ sent[c] < Sends /\ ~unread[c] /\ sent' = [sent EXCEPT ![c] = @ + 1]
           /\ unread' = [unread EXCEPT ![c] = TRUE] /\ report' = [report EXCEPT ![c] = TRUE]
           /\ UNCHANGED <<state, at, holder, found>>

\* One epoll_wait. A report that nobody waits for stays in the state.
Collect == /\ holder = "none" /\ found = {}
           /\ \E S \in SUBSET {c \in Conns : report[c]} :
                /\ S # {} /\ report' = [c \in Conns |-> report[c] /\ c \notin S]
                /\ found' = {c \in S : state[c] = "waiting"}
                /\ state' = [c \in Conns |-> IF c \in S /\ (state[c] = "waiting" \/ Fault # "forgetReport")
                                             THEN "ready" ELSE state[c]]
                /\ at' = [c \in Conns |-> IF c \in S /\ state[c] = "waiting" THEN "found" ELSE at[c]]
           /\ UNCHANGED <<unread, holder, sent>>

Take(c) == /\ holder = "none" /\ c \in found /\ found' = found \ {c} /\ holder' = c
           /\ at' = [at EXCEPT ![c] = "consume"] /\ UNCHANGED <<unread, report, state, sent>>
\* The watching thread is free once its connection waits again.
Leave(c) == /\ holder = c /\ at[c] \notin Running \cup {"stuck"} /\ holder' = "none"
            /\ UNCHANGED <<unread, report, state, at, found, sent>>
\* The second thread cannot tell a blocked handler from a slow one.
TakeOver(c) == /\ Fault # "noTakeOver" /\ holder = c /\ at[c] \in {"handler", "stuck"} /\ holder' = "none"
               /\ found' = {}
               /\ at' = [d \in Conns |-> IF d \in found /\ Fault # "keepBatch" THEN "pool" ELSE at[d]]
               /\ UNCHANGED <<unread, report, state, sent>>

Step(c) == /\ \/ /\ at[c] = "pool" /\ at' = [at EXCEPT ![c] = "consume"] /\ UNCHANGED <<unread, state>>
              \/ /\ at[c] = "consume" /\ at' = [at EXCEPT ![c] = "try"]
                 /\ state' = [state EXCEPT ![c] = "idle"] /\ UNCHANGED unread
              \/ /\ at[c] = "try" /\ unread' = [unread EXCEPT ![c] = FALSE]
                 /\ at' = [at EXCEPT ![c] = IF unread[c] THEN "handler" ELSE "arm"] /\ UNCHANGED state
              \* A short read left nothing, so the next one waits at once.
              \/ /\ at[c] = "handler" /\ at' = [at EXCEPT ![c] = "arm"] /\ UNCHANGED <<unread, state>>
              \/ /\ at[c] = "arm" /\ UNCHANGED unread
                 /\ IF state[c] = "idle" \/ Fault = "armBlind"
                    THEN state' = [state EXCEPT ![c] = "waiting"] /\ at' = [at EXCEPT ![c] = "await"]
                    ELSE at' = [at EXCEPT ![c] = "consume"] /\ UNCHANGED state
           /\ UNCHANGED <<report, holder, found, sent>>
Block(c) == /\ at[c] = "handler" /\ at' = [at EXCEPT ![c] = "stuck"]
            /\ UNCHANGED <<unread, report, state, holder, found, sent>>

Next == \/ Collect \/ \E c \in Conns : Send(c) \/ Take(c) \/ Leave(c) \/ TakeOver(c) \/ Step(c) \/ Block(c)
        \/ UNCHANGED vars
Spec == /\ Init /\ [][Next]_vars /\ SF_vars(Collect)
        /\ \A c \in Conns : WF_vars(Take(c)) /\ WF_vars(Leave(c)) /\ WF_vars(TakeOver(c)) /\ WF_vars(Step(c))

\* One thread at a time runs a connection.
Rules == \A c \in found : at[c] = "found" /\ holder # c
\* Bytes nobody has read are never forgotten.
Remembered == \A c \in Conns : unread[c] => report[c] \/ state[c] = "ready" \/ at[c] \in {"try", "stuck"}
Served == \A c \in Conns : unread[c] ~> (~unread[c] \/ at[c] = "stuck")
=============================================================================
