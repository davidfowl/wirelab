--------------------------- MODULE PrefixRelay ---------------------------
EXTENDS Naturals, Sequences
CONSTANTS Modes, Fault
VARIABLES mode, client, relay, slot, waiter, retired, eof, sends, requests, replies, delivered
vars == <<mode, client, relay, slot, waiter, retired, eof, sends, requests, replies, delivered>>

\* One reusable upstream slot. All other slots stay occupied by partial
\* requests throughout this finite exercise. First GET and the next G
\* arrive together downstream. One queue scan after the idle threshold.
Init == /\ mode \in Modes /\ client = "ready" /\ relay = "ready"
        /\ slot = "old" /\ waiter = "away" /\ retired = FALSE /\ eof = FALSE
        /\ sends = <<>> /\ requests = <<>> /\ replies = <<>> /\ delivered = <<>>

Prefix ==
    /\ client = "ready" /\ client' = "prefix"
    /\ UNCHANGED <<mode, relay, slot, waiter, retired, eof, sends, requests, replies, delivered>>
First ==
    /\ client = "prefix" /\ relay = "ready"
    /\ relay' = IF mode = "hold" THEN "heldG" ELSE "forwardedG"
    /\ slot' = "first" /\ requests' = <<"first">>
    /\ UNCHANGED <<mode, client, waiter, retired, eof, sends, replies, delivered>>
Respond ==
    /\ slot \in {"first", "same", "fresh", "waiter"}
    /\ replies' = Append(replies, slot)
    /\ slot' = IF slot = "first" THEN IF relay = "heldG" THEN "idle" ELSE "partial"
               ELSE "free"
    /\ waiter' = IF slot = "waiter" THEN "served" ELSE waiter
    /\ UNCHANGED <<mode, client, relay, retired, eof, sends, requests, delivered>>
DeliverFirst ==
    /\ client = "prefix" /\ replies = <<"first">>
    /\ client' = "first" /\ delivered' = <<1>>
    /\ UNCHANGED <<mode, relay, slot, waiter, retired, eof, sends, requests, replies>>

Queue ==
    /\ client = "first" /\ waiter = "away" /\ waiter' = "queued"
    /\ UNCHANGED <<mode, client, relay, slot, retired, eof, sends, requests, replies, delivered>>
Scan ==
    /\ waiter = "queued" /\ waiter' = "checked"
    /\ retired' = (slot = "idle" \/ Fault = "active")
    /\ slot' = IF retired' THEN "free" ELSE slot
    /\ UNCHANGED <<mode, client, relay, eof, sends, requests, replies, delivered>>
AcceptWaiter ==
    /\ waiter = "checked" /\ slot = "free"
    /\ waiter' = "accepted" /\ slot' = "waiter" /\ requests' = Append(requests, "waiter")
    /\ UNCHANGED <<mode, client, relay, retired, eof, sends, replies, delivered>>
ObserveEOF ==
    /\ retired /\ ~eof /\ eof' = TRUE
    /\ UNCHANGED <<mode, client, relay, slot, waiter, retired, sends, requests, replies, delivered>>

\* The driver reads the waiter reply after old EOF or after the second
\* response. The server may have sent that reply before either observation.
ObserveWaiter ==
    /\ waiter = "served" /\ (eof \/ client = "done") /\ waiter' = "observed"
    /\ UNCHANGED <<mode, client, relay, slot, retired, eof, sends, requests, replies, delivered>>
Suffix ==
    /\ client = "first" /\ client' = "suffix"
    /\ IF mode = "hold" THEN waiter = "observed" ELSE waiter = "checked"
    /\ UNCHANGED <<mode, relay, slot, waiter, retired, eof, sends, requests, replies, delivered>>
\* No second GET byte was sent upstream in heldG. Fresh is its first
\* transmission, not a retry. In forwardedG only the suffix is sent.
Second ==
    /\ client = "suffix" /\ sends = <<>>
    /\ (relay = "forwardedG" /\ slot = "partial") \/
       (relay = "heldG" /\ eof /\ waiter = "observed" /\ slot = "free")
    /\ LET route == IF relay = "forwardedG" THEN "same"
                    ELSE IF Fault = "stale" THEN "stale" ELSE "fresh"
       IN /\ sends' = <<route>> /\ relay' = "sent"
          /\ slot' = IF route = "stale" THEN slot ELSE route
          /\ requests' = IF route = "stale" THEN requests ELSE Append(requests, route)
    /\ UNCHANGED <<mode, client, waiter, retired, eof, replies, delivered>>
RangeReplies == {replies[i] : i \in DOMAIN replies}
DeliverSecond ==
    /\ client = "suffix" /\ ("same" \in RangeReplies \/ "fresh" \in RangeReplies)
    /\ client' = "done" /\ delivered' = Append(delivered, 2)
    /\ UNCHANGED <<mode, relay, slot, waiter, retired, eof, sends, requests, replies>>

\* An extra write attempt is a fault even without an extra parsed GET.
Duplicate ==
    /\ Fault = "duplicate" /\ Len(sends) = 1 /\ slot = "same"
    /\ sends' = Append(sends,"same")
    /\ UNCHANGED <<mode, client, relay, slot, waiter, retired, eof, requests, replies, delivered>>
Done == client = "done" /\ waiter = "observed"
Work == Prefix \/ First \/ Respond \/ DeliverFirst \/ Queue \/ Scan \/ AcceptWaiter
        \/ ObserveEOF \/ ObserveWaiter \/ Duplicate \/ Suffix \/ Second \/ DeliverSecond
Next == Work \/ (Done /\ UNCHANGED vars)
\* Every non-stuttering action advances a finite stage. Assume reliable
\* ordered delivery on live sockets and weak fairness of aggregate work.
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)
Expected == IF mode = "hold" THEN <<"first", "waiter", "fresh">>
            ELSE <<"first", "same", "waiter">>
IsPrefix(a,b) == Len(a) <= Len(b) /\ a = SubSeq(b,1,Len(a))
Order == IsPrefix(requests,Expected) /\ IsPrefix(replies,requests) /\ IsPrefix(delivered,<<1,2>>)
NoReplay == Len(sends) <= 1 /\ (eof => sends \in {<<>>, <<"fresh">>})
ForwardedProtected == mode = "forward" => ~retired
DownstreamProtected == ~retired
Progress == <>(Done /\ requests = Expected /\ replies = Expected /\ delivered = <<1,2>>)
Witness == ~Done
=========================================================================
