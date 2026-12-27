------------------------------ MODULE Watch ------------------------------
EXTENDS Naturals, FiniteSets
CONSTANTS Conns, Workers, Stuck, Sends, Fault
\* The hand-over in src/blood/room.blood. One worker at a time has the watch
\* and sees which connections got bytes. The socket reports new bytes once.
\* One action is one kernel call or one stay under a lock.
VARIABLES at, unread, report, news, sent, step, holder, stopping, noticed, out
vars == <<at, unread, report, news, sent, step, holder, stopping, noticed, out>>

Free == {w \in Workers : step[w] = "free"}
Blocked == {w \in Workers : step[w] = "stuck"}
Mine(w) == CHOOSE c \in Conns : at[c] = w

Init == /\ at = [c \in Conns |-> "seat"] /\ unread = [c \in Conns |-> FALSE]
        /\ report = [c \in Conns |-> FALSE] /\ news = [c \in Conns |-> FALSE]
        /\ sent = [c \in Conns |-> 0] /\ step = [w \in Workers |-> "free"]
        /\ holder = "aside" /\ stopping = FALSE /\ noticed = FALSE
        /\ out = [c \in Conns |-> FALSE]

\* A client may write whenever it likes.
Send(c) == /\ sent[c] < Sends /\ ~unread[c]
           /\ sent' = [sent EXCEPT ![c] = @ + 1]
           /\ unread' = [unread EXCEPT ![c] = TRUE] /\ report' = [report EXCEPT ![c] = ~out[c]]
           /\ UNCHANGED <<at, news, step, holder, stopping, noticed, out>>

\* The watch sees a report. A waiting connection goes to a worker. For one
\* that is with a worker, the report is kept for its return.
See(c) == /\ holder # "aside" /\ report[c] /\ report' = [report EXCEPT ![c] = FALSE]
          /\ IF at[c] = "seat"
             THEN /\ UNCHANGED news
                  /\ \/ /\ at' = [at EXCEPT ![c] = "queue"] /\ UNCHANGED <<step, holder>>
                     \/ /\ holder \in Workers /\ at' = [at EXCEPT ![c] = holder]
                        /\ step' = [step EXCEPT ![holder] = "clear"] /\ holder' = "aside"
             ELSE /\ news' = [news EXCEPT ![c] = Fault # "forgetNews"]
                  /\ UNCHANGED <<at, step, holder, out>>
          /\ UNCHANGED <<unread, sent, stopping, noticed, out>>

\* The worker with the watch looks here before it waits for reports.
Pick(w) == /\ step[w] = "free" /\ (holder = w => Fault # "watchFirst")
           /\ holder' = IF holder = w THEN "aside" ELSE holder
           /\ \E c \in Conns : at[c] = "queue" /\ at' = [at EXCEPT ![c] = w]
           /\ step' = [step EXCEPT ![w] = "clear"]
           /\ UNCHANGED <<unread, report, news, sent, stopping, noticed, out>>

\* Forget earlier reports first, then read until the socket is empty.
Clear(w) == /\ step[w] = "clear"
            /\ news' = [news EXCEPT ![Mine(w)] = IF Fault = "clearLate" THEN @ ELSE FALSE]
            /\ step' = [step EXCEPT ![w] = "read"]
            /\ UNCHANGED <<at, unread, report, sent, holder, stopping, noticed, out>>
Read(w) == /\ step[w] = "read" /\ unread' = [unread EXCEPT ![Mine(w)] = FALSE]
           /\ step' = [step EXCEPT ![w] = IF unread[Mine(w)] THEN "serve"
                                          ELSE IF Fault = "clearLate" THEN "late" ELSE "back"]
           /\ UNCHANGED <<at, report, news, sent, holder, stopping, noticed, out>>
Late(w) == /\ step[w] = "late" /\ news' = [news EXCEPT ![Mine(w)] = FALSE]
           /\ step' = [step EXCEPT ![w] = "back"]
           /\ UNCHANGED <<at, unread, report, sent, holder, stopping, noticed, out>>
Serve(w) == /\ step[w] = "serve" /\ step' = [step EXCEPT ![w] = "clear"]
            /\ UNCHANGED <<at, unread, report, news, sent, holder, stopping, noticed, out>>
\* Some handlers never return.
Block(w) == /\ step[w] = "serve" /\ Cardinality(Blocked) < Stuck
            /\ step' = [step EXCEPT ![w] = "stuck"]
            /\ UNCHANGED <<at, unread, report, news, sent, holder, stopping, noticed, out>>
\* A worker that stays with a client after a large reply takes the connection
\* out of the poll set, if nobody else has the watch.
Leave(w) == /\ step[w] = "serve" /\ holder = "aside" /\ ~out[Mine(w)]
            /\ out' = [out EXCEPT ![Mine(w)] = TRUE] /\ report' = [report EXCEPT ![Mine(w)] = FALSE]
            /\ UNCHANGED <<at, unread, news, sent, step, holder, stopping, noticed>>
\* Only the watch can put it back, and that reports what has come meanwhile.
Join(c) == /\ holder # "aside" /\ at[c] = "stray" /\ at' = [at EXCEPT ![c] = "seat"]
           /\ out' = [out EXCEPT ![c] = FALSE]
           /\ report' = [report EXCEPT ![c] = unread[c] /\ Fault # "joinSilently"]
           /\ UNCHANGED <<unread, news, sent, step, holder, stopping, noticed>>
Back(w) == /\ step[w] = "back" /\ step' = [step EXCEPT ![w] = "free"]
           /\ at' = [at EXCEPT ![Mine(w)] = IF out[Mine(w)] /\ Fault # "forgetToJoin" THEN "stray"
                                            ELSE IF news[Mine(w)] THEN "queue" ELSE "seat"]
           /\ news' = [news EXCEPT ![Mine(w)] = FALSE]
           /\ UNCHANGED <<unread, report, sent, holder, stopping, noticed, out>>

\* A worker sets the watch aside to serve. Another one takes it up, or the
\* watchdog keeps it until a worker is free.
TakeUp(w) == /\ holder = "aside" /\ step[w] = "free" /\ holder' = w
             /\ UNCHANGED <<at, unread, report, news, sent, step, stopping, noticed, out>>
Guard == /\ holder = "aside" /\ Fault # "waitForWorker" /\ holder' = "dog"
         /\ UNCHANGED <<at, unread, report, news, sent, step, stopping, noticed, out>>
Offer == /\ holder = "dog" /\ Free # {} /\ holder' = "aside"
         /\ UNCHANGED <<at, unread, report, news, sent, step, stopping, noticed, out>>

Stop == /\ ~stopping /\ stopping' = TRUE
        /\ UNCHANGED <<at, unread, report, news, sent, step, holder, noticed, out>>
Notice == /\ stopping /\ ~noticed /\ holder # "aside" /\ noticed' = TRUE
          /\ UNCHANGED <<at, unread, report, news, sent, step, holder, stopping, out>>

Work(w) == Pick(w) \/ Clear(w) \/ Read(w) \/ Late(w) \/ Serve(w) \/ Back(w)
Next == \/ \E c \in Conns : Send(c) \/ See(c) \/ Join(c)
        \/ \E w \in Workers : Work(w) \/ Block(w) \/ Leave(w) \/ TakeUp(w)
        \/ Guard \/ Offer \/ Stop \/ Notice
        \/ UNCHANGED vars
\* The watch can go round while others act, so a step that is enabled again
\* and again must happen.
Spec == /\ Init /\ [][Next]_vars /\ WF_vars(Guard) /\ WF_vars(Offer) /\ SF_vars(Notice)
        /\ \A c \in Conns : SF_vars(See(c) \/ Join(c))
        /\ \A w \in Workers : SF_vars(Work(w)) /\ SF_vars(TakeUp(w))

Rules == /\ \A w \in Workers : Cardinality({c \in Conns : at[c] = w}) = IF step[w] = "free" THEN 0 ELSE 1
         /\ holder \in Workers => step[holder] = "free"
\* Bytes nobody has read are never forgotten.
Remembered == \A c \in Conns : unread[c] => \/ report[c] \/ news[c] \/ at[c] = "queue" \/ out[c]
                                            \/ at[c] \in Workers /\ step[at[c]] \in {"clear", "read", "serve", "stuck"}
Served == \A c \in Conns : unread[c] ~> (~unread[c] \/ at[c] \in Blocked)
Told == stopping ~> noticed
=============================================================================
