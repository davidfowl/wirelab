---------------------------- MODULE Phases ----------------------------
EXTENDS Naturals
CONSTANT Uploads, Clients, Fault
VARIABLES done, arrived, started, ready
vars == <<done, arrived, started, ready>>

\* Start after /free and the last refusal. Each completion has a
\* successful checksum. No yield between updating served, observing
\* the cut and setting the Event. Ignore later response durations.
Init == /\ done = 0 /\ arrived = 0 /\ started = 0 /\ ready = FALSE
Finish == /\ done < Uploads /\ done' = done + 1
          /\ ready' = (ready \/ (Fault # "lost" /\
                     done' = (IF Fault = "early" THEN Uploads - 1 ELSE Uploads)))
          /\ UNCHANGED <<arrived, started>>
Arrive == /\ arrived < Clients /\ arrived' = arrived + 1
          /\ UNCHANGED <<done, started, ready>>
Get == /\ ready /\ started < arrived /\ started' = started + 1
       /\ UNCHANGED <<done, arrived, ready>>
Complete == done = Uploads /\ started = Clients
Next == Finish \/ Arrive \/ Get
Spec == Init /\ [][Next]_vars /\ WF_vars(Next)
Separate == started = 0 \/ done = Uploads
Progress == <>Complete
=======================================================================
