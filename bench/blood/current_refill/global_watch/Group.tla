------------------------------- MODULE Group ---------------------------------
EXTENDS Naturals
CONSTANT Mode
VARIABLES cursor, owner, news, lock, held, delivered
vars == <<cursor, owner, news, lock, held, delivered>>

\* A worker holds one returning guest. The only matching event is
\* number 17. All other events refer to different registrations.
Init == /\ cursor = 0 /\ owner = "worker" /\ news = FALSE
        /\ lock = FALSE /\ held = 0 /\ delivered = 0

Take == /\ ~lock /\ cursor < 17
        /\ lock' = TRUE /\ held' = 0
        /\ UNCHANGED <<cursor, owner, news, delivered>>

Event == /\ lock /\ cursor < 17
         /\ cursor' = cursor + 1 /\ held' = held + 1
         /\ lock' = (cursor' < 17 /\ (held' < 16 \/ Mode = "extend"))
         /\ IF cursor' = 17 THEN
               IF owner = "worker"
               THEN /\ news' = (Mode # "forget") /\ UNCHANGED <<owner, delivered>>
               ELSE /\ owner' = "due" /\ delivered' = delivered + 1 /\ UNCHANGED news
            ELSE UNCHANGED <<owner, news, delivered>>

PutBack == /\ ~lock /\ owner = "worker"
           /\ owner' = IF news THEN "job" ELSE "seated"
           /\ delivered' = IF news THEN delivered + 1 ELSE delivered
           /\ news' = FALSE /\ UNCHANGED <<cursor, lock, held>>

Next == Take \/ Event \/ PutBack \/ UNCHANGED vars
Goal == /\ held <= 16
        /\ ((cursor = 17 /\ owner # "worker") => delivered = 1)
==============================================================================
