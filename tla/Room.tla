------------------------------ MODULE Room ------------------------------
EXTENDS Naturals, FiniteSets, TLC
CONSTANTS Conns, Workers, Limit, Sends, Fault
\* The hand-over in src/rattle/src/room.rs. A connection waits in a seat and
\* one epoll event moves it to a worker. Another thread can run between any
\* two steps. One action is one kernel call or one stay under the lock.
VARIABLES place, unread, sent, closing, seat, turn, armed, token, got, own,
          looking, held, ok, parting
vars == <<place, unread, sent, closing, seat, turn, armed, token, got, own, looking, held, ok, parting>>

None == "none"
Seats == 1..Limit
Quiet == [kind |-> "quiet"]
Listener == [kind |-> "listener"]
At(i, t, c) == [kind |-> "seat", seat |-> i, turn |-> t, of |-> c]
Open == Cardinality({c \in Conns : place[c] \in {"seat", "work", "between"}})

Init == /\ place = [c \in Conns |-> "queue"]
        /\ unread = [c \in Conns |-> FALSE] /\ sent = [c \in Conns |-> 0]
        /\ closing = [c \in Conns |-> FALSE]
        /\ seat = [i \in Seats |-> None] /\ turn = [i \in Seats |-> 0]
        /\ armed = [c \in Conns |-> FALSE] /\ token = [c \in Conns |-> Quiet]
        /\ got = [w \in Workers |-> Quiet] /\ own = [w \in Workers |-> None]
        /\ looking = TRUE /\ held = None /\ ok = TRUE
        /\ parting = [w \in Workers |-> FALSE]

\* Nothing about a closed connection matters any more.
Forget(c) == /\ unread' = [unread EXCEPT ![c] = FALSE] /\ sent' = [sent EXCEPT ![c] = 0]
             /\ closing' = [closing EXCEPT ![c] = FALSE] /\ armed' = [armed EXCEPT ![c] = FALSE]
             /\ token' = [token EXCEPT ![c] = Quiet]

Free(w) == got[w] = Quiet /\ own[w] = None

\* A client may write whenever it likes, also while nobody serves it.
Send(c) == /\ place[c] # "gone" /\ sent[c] < Sends /\ ~unread[c]
           /\ sent' = [sent EXCEPT ![c] = @ + 1] /\ unread' = [unread EXCEPT ![c] = TRUE]
           /\ UNCHANGED <<place, closing, seat, turn, armed, token, got, own, looking, held, ok, parting>>

\* epoll_wait. EPOLLONESHOT disarms the entry it reports. A closing
\* connection reports the end of the peer.
Event(w, c) == /\ Free(w) /\ armed[c] /\ (unread[c] \/ closing[c]) /\ place[c] # "gone"
               /\ got' = [got EXCEPT ![w] = token[c]] /\ armed' = [armed EXCEPT ![c] = FALSE]
               /\ UNCHANGED <<place, unread, sent, closing, seat, turn, token, own, looking, held, ok, parting>>
Arrival(w) == /\ Free(w) /\ looking /\ \E c \in Conns : place[c] = "queue"
              /\ got' = [got EXCEPT ![w] = Listener] /\ looking' = FALSE
              /\ UNCHANGED <<place, unread, sent, closing, seat, turn, armed, token, own, held, ok, parting>>

\* Accept one client. With no place left, hold it and look no further.
Accept(w, c) == /\ got[w] = Listener /\ place[c] = "queue"
                /\ got' = [got EXCEPT ![w] = Quiet]
                /\ IF Open < Limit
                   THEN /\ place' = [place EXCEPT ![c] = "work"] /\ own' = [own EXCEPT ![w] = c]
                        /\ looking' = TRUE /\ UNCHANGED held
                        /\ \E now \in BOOLEAN : parting' = [parting EXCEPT ![w] = now]
                   ELSE /\ place' = [place EXCEPT ![c] = "held"] /\ held' = c
                        /\ UNCHANGED <<own, looking, parting>>
                /\ UNCHANGED <<unread, sent, closing, seat, turn, armed, token, ok>>

\* The turn tells a late event that its connection has left the seat.
Take(w) == /\ got[w].kind = "seat" /\ got' = [got EXCEPT ![w] = Quiet]
           /\ LET i == got[w].seat
                  c == seat[i]
              IN IF c # None /\ (got[w].turn = turn[i] \/ Fault = "noTurn")
                 THEN /\ own' = [own EXCEPT ![w] = c] /\ seat' = [seat EXCEPT ![i] = None]
                      /\ turn' = [turn EXCEPT ![i] = @ + 1] /\ place' = [place EXCEPT ![c] = "work"]
                      /\ ok' = (ok /\ got[w].of = c)
                 ELSE UNCHANGED <<own, seat, turn, place, ok>>
           /\ UNCHANGED <<unread, sent, closing, armed, token, looking, held, parting>>

Serve(w) == /\ own[w] # None /\ ~parting[w] /\ unread[own[w]] /\ ~closing[own[w]]
            /\ unread' = [unread EXCEPT ![own[w]] = FALSE]
            /\ UNCHANGED <<place, sent, closing, seat, turn, armed, token, got, own, looking, held, ok, parting>>

\* A worker looks before it gives a connection back. Only a new one may go
\* back at once, when no other worker is free.
Part(w) == /\ own[w] # None /\ ~parting[w] /\ ~unread[own[w]] /\ ~closing[own[w]]
           /\ parting' = [parting EXCEPT ![w] = TRUE]
           /\ UNCHANGED <<place, unread, sent, closing, seat, turn, armed, token, got, own, looking, held, ok>>
\* Re-arming reports bytes that arrived since the last read.
Vacant(i) == seat[i] = None /\ \A c \in Conns : place[c] = "between" => token[c].seat # i
Sit(w, i) == LET c == own[w] IN
    /\ c # None /\ parting[w] /\ Vacant(i) /\ parting' = [parting EXCEPT ![w] = FALSE]
    /\ own' = [own EXCEPT ![w] = None] /\ armed' = [armed EXCEPT ![c] = TRUE]
    /\ token' = [token EXCEPT ![c] = At(i, turn[i], c)]
    /\ IF Fault = "armFirst"
       THEN place' = [place EXCEPT ![c] = "between"] /\ UNCHANGED seat
       ELSE place' = [place EXCEPT ![c] = "seat"] /\ seat' = [seat EXCEPT ![i] = c]
    /\ UNCHANGED <<unread, sent, closing, turn, got, looking, held, ok>>
Settle(c) == /\ place[c] = "between" /\ place' = [place EXCEPT ![c] = "seat"]
             /\ seat' = [seat EXCEPT ![token[c].seat] = c]
             /\ UNCHANGED <<unread, sent, closing, turn, armed, token, got, own, looking, held, ok, parting>>

\* The worker's connection ends, and a held client takes its place.
Leave(w) == LET c == own[w] IN
    /\ c # None /\ ~parting[w] /\ (closing[c] \/ sent[c] = Sends) /\ (closing[c] \/ ~unread[c])
    /\ IF held = None
       THEN /\ place' = [place EXCEPT ![c] = "gone"] /\ own' = [own EXCEPT ![w] = None]
            /\ UNCHANGED <<held, looking>>
       ELSE /\ place' = [place EXCEPT ![c] = "gone", ![held] = "work"] /\ own' = [own EXCEPT ![w] = held]
            /\ held' = None /\ looking' = (Fault # "forgetListener")
    /\ Forget(c) /\ UNCHANGED <<seat, turn, got, ok, parting>>

\* The keeper. A deadline may pass at any time, and a full listener may take
\* the place of a quiet client. Neither closes one whose request is here.
Close(c) == /\ place[c] = "seat" /\ ~closing[c] /\ (~unread[c] \/ Fault = "closeUnread")
            /\ closing' = [closing EXCEPT ![c] = TRUE] /\ ok' = (ok /\ ~unread[c])
            /\ UNCHANGED <<place, unread, sent, seat, turn, armed, token, got, own, looking, held, parting>>

KeeperDrop(i) == LET c == seat[i] IN
    /\ c # None /\ closing[c]
    /\ place' = [place EXCEPT ![c] = "gone"] /\ seat' = [seat EXCEPT ![i] = None]
    /\ turn' = [turn EXCEPT ![i] = @ + 1] /\ Forget(c)
    /\ UNCHANGED <<got, own, looking, held, ok, parting>>
KeeperSeat(i) ==
    /\ held # None /\ Open < Limit /\ Vacant(i)
    /\ place' = [place EXCEPT ![held] = "seat"] /\ seat' = [seat EXCEPT ![i] = held]
    /\ armed' = [armed EXCEPT ![held] = TRUE] /\ token' = [token EXCEPT ![held] = At(i, turn[i], held)]
    /\ held' = None /\ looking' = (Fault # "forgetListener")
    /\ UNCHANGED <<unread, sent, closing, turn, got, own, ok, parting>>

Work(w) == \/ Arrival(w) \/ Take(w) \/ Serve(w) \/ Part(w) \/ Leave(w)
           \/ \E c \in Conns : Event(w, c) \/ Accept(w, c)
           \/ \E i \in Seats : Sit(w, i)
Keeper == \/ \E c \in Conns : Settle(c) \/ (held # None /\ Close(c))
          \/ \E i \in Seats : KeeperDrop(i) \/ KeeperSeat(i)
Next == \/ \E w \in Workers : Work(w)
        \/ Keeper
        \/ \E c \in Conns : Send(c) \/ Close(c)
Spec == /\ Init /\ [][Next]_vars /\ WF_vars(Keeper)
        /\ \A w \in Workers : WF_vars(Work(w))

\* Clients and workers are alike. Use this for the safety run only.
Alike == Permutations(Conns) \cup Permutations(Workers)

\* A connection is in one seat or with one worker, never both.
OneOwner == \A c \in Conns :
    LET n == Cardinality({w \in Workers : own[w] = c}) + Cardinality({i \in Seats : seat[i] = c})
    IN n = (IF place[c] \in {"seat", "work"} THEN 1 ELSE 0)
Capacity == Open <= Limit
\* An event reaches its own connection only, and no close overtakes a request.
Rules == ok
\* A request at an open connection gets a worker.
Served == \A c \in Conns : (place[c] = "seat" /\ unread[c] /\ ~closing[c]) ~> (~unread[c])
\* Nobody stays in the accept queue.
Admitted == \A c \in Conns : <>(place[c] # "queue")
=========================================================================
