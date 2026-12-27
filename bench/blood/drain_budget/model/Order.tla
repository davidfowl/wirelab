------------------------------- MODULE Order -------------------------------
EXTENDS Naturals, Sequences, FiniteSets
CONSTANT Fault
\* Identities in join order. Slot numbers need not increase with arrival.
Held == <<5,3,7,2,6,1,4>>
Normal == <<8,9>>
VARIABLES due, held, h, n, grant, watch, served, returned, markerOK
vars == <<due,held,h,n,grant,watch,served,returned,markerOK>>

Init ==
    /\ due = <<>> /\ held = 0 /\ h = 0 /\ n = 0 /\ grant = FALSE
    /\ watch = "first" /\ served = <<>> /\ returned = <<>> /\ markerOK = TRUE

\* One watch owner runs the whole Blood swap loop before any other action.
\* TLA+ indexes from one. Carry the displaced element to the next swap.
RECURSIVE Insert(_,_,_)
Insert(s, item, i) ==
    IF i > Len(s) THEN
        IF Fault = "drop" /\ i > 1 THEN s ELSE Append(s,item)
    ELSE Insert([s EXCEPT ![i] = item],s[i],i+1)

Join ==
    /\ h < Len(Held) /\ ~grant /\ held = Len(due)
    /\ h' = h + 1 /\ held' = held + 1
    /\ due' = IF Fault = "lifo" THEN Append(due,Held[h+1])
              ELSE Insert(due,Held[h+1],1)
    /\ UNCHANGED <<n,grant,watch,served,returned,markerOK>>

Ordinary ==
    /\ n < Len(Normal) /\ n' = n + 1 /\ due' = Append(due,Normal[n+1])
    /\ UNCHANGED <<h,held,grant,watch,served,returned,markerOK>>

\* Abstract release_one or expiry. Neither bypasses ordinary work.
Release ==
    /\ held > 0 /\ ~grant /\ grant' = TRUE
    /\ UNCHANGED <<due,held,h,n,watch,served,returned,markerOK>>

Pop ==
    /\ Len(due) > 0
    /\ LET protected == Len(due) = held
           item == due[Len(due)]
       IN /\ (~protected \/ grant)
          /\ served' = Append(served,item)
          /\ due' = SubSeq(due,1,Len(due)-1)
          /\ held' = IF protected THEN held-1 ELSE held
          /\ grant' = IF protected THEN FALSE ELSE grant
          /\ markerOK' = IF protected /\ held > 1
                        THEN due[IF Fault = "marker" THEN 1 ELSE held] = item
                        ELSE markerOK
    /\ UNCHANGED <<h,n,watch,returned>>

\* The watch moves with its vector and pending grant. No owner pops it
\* while it is aside. Abandonment bypasses normal scheduling.
HandOff ==
    /\ watch = "first" /\ watch' = "aside"
    /\ due' = IF Fault = "handoff" THEN <<>> ELSE due
    /\ UNCHANGED <<held,h,n,grant,served,returned,markerOK>>
Take ==
    /\ watch = "aside" /\ watch' = "second"
    /\ UNCHANGED <<due,held,h,n,grant,served,returned,markerOK>>
Abandon ==
    /\ watch' = IF watch = "second" THEN "returned" ELSE "closed"
    /\ returned' = due /\ due' = <<>>
    /\ held' = 0 /\ grant' = FALSE
    /\ UNCHANGED <<h,n,served,markerOK>>

Done == watch \in {"returned","closed"} \/ (h = Len(Held) /\ n = Len(Normal) /\ due = <<>>)
Step ==
    /\ ~Done
    /\ (Take \/ (watch # "aside" /\ (Join \/ Ordinary \/ Release \/ Pop \/ HandOff \/ Abandon)))
Spec == Init /\ [][Step \/ (Done /\ UNCHANGED vars)]_vars /\ WF_vars(Step)
Complete == <>Done

Items(s) == {s[i] : i \in 1..Len(s)}
Conserved ==
    /\ Items(due \o served \o returned) = Items(SubSeq(Held,1,h) \o SubSeq(Normal,1,n))
    /\ Len(due) + Len(served) + Len(returned) = h+n
Priority ==
    /\ held \in 0..Len(due)
    /\ \A i \in 1..Len(due) : (due[i] \in Items(Held)) = (i <= held)
FIFO ==
    LET actual == SelectSeq(served,LAMBDA x : x \in Items(Held))
    IN actual = SubSeq(Held,1,Len(actual))
Publication == markerOK
\* Require a full stack at abandonment by the second worker,
\* with all seven held and both ordinary reports returned.
NoFullReturn == watch # "returned" \/ Len(returned) < 9
=============================================================================
