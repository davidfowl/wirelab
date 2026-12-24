-------------------------- MODULE Pipeline --------------------------
EXTENDS Naturals, Sequences, FiniteSets
CONSTANTS N, Limit, Fault
VARIABLES sent, forwarded, replies, relayed, read, proxy, client
vars == <<sent, forwarded, replies, relayed, read, proxy, client>>
Finals(k) == Cardinality({i \in 1..k : replies[i] # 103})
Done == Finals(Len(replies)) = N /\ read = Len(replies)
Init == /\ sent = 0 /\ forwarded = 0 /\ replies = <<>>
        /\ relayed = 0 /\ read = 0 /\ proxy = 0 /\ client = 0
Send == /\ sent < N /\ sent' = sent + 1
        /\ UNCHANGED <<forwarded,replies,relayed,read,proxy,client>>
Forward == /\ forwarded < sent /\ forwarded' = forwarded + 1
           /\ UNCHANGED <<sent,replies,relayed,read,proxy,client>>
Respond ==
    LET n == Finals(Len(replies)) IN
    /\ n < forwarded
    /\ \/ replies' = Append(replies, IF n = 0 THEN 200 ELSE 204)
       \/ /\ Len(replies) - n < Limit
          /\ replies' = Append(replies,103)
    /\ UNCHANGED <<sent,forwarded,relayed,read,proxy,client>>
Advance(who,i) == IF replies[i] = 103 /\ Fault # who THEN 0 ELSE 1
Relay == /\ relayed < Len(replies) /\ proxy < forwarded
         /\ relayed' = relayed + 1
         /\ proxy' = proxy + Advance("proxy",relayed+1)
         /\ UNCHANGED <<sent,forwarded,replies,read,client>>
Receive == /\ read < relayed /\ client < sent
           /\ read' = read + 1
           /\ client' = client + Advance("client",read+1)
           /\ UNCHANGED <<sent,forwarded,replies,relayed,proxy>>
Work == Send \/ Forward \/ Respond \/ Relay \/ Receive
Next == Work \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)
Bounds == client <= sent /\ proxy <= forwarded
Ownership == proxy = Finals(relayed) /\ client = Finals(read)
Completion == <>Done
=====================================================================
