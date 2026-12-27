---------------------------- MODULE Revisit ----------------------------
EXTENDS Naturals
CONSTANT Policy
VARIABLES now, cutoff, seat, phase, wake
vars == <<now,cutoff,seat,phase,wake>>

\* Milliseconds after a protected pop. Model only its immediate successor.
Init ==
    /\ now = 0 /\ cutoff \in {20,60} /\ seat = "absent"
    /\ phase = "look" /\ wake = 0

\* The worker's 35 ms hold is a lower bound. It can return later,
\* either as ordinary work or as a visible drain lasting to the cutoff.
Publish ==
    /\ phase # "grant" /\ seat = "absent" /\ now >= 35
    /\ seat' \in {"ordinary","drain"}
    /\ UNCHANGED <<now,cutoff,phase,wake>>

\* Check the marked seat first. Keep the result even if a worker
\* returns between this read and the drain lookup.
Inspect ==
    /\ phase = "look"
    /\ LET mark == IF Policy = "fifo" THEN 10 ELSE cutoff
       IN phase' = IF now < mark /\ seat = "absent" THEN "pending" ELSE "clear"
    /\ UNCHANGED <<now,cutoff,seat,wake>>

Decide ==
    /\ phase \in {"pending","clear"}
    /\ LET pending == phase = "pending"
           release == now >= cutoff \/ (~pending /\ seat # "drain")
           revisit == IF Policy = "fifo" THEN 10
                      ELSE IF Policy = "unclipped" \/ now + 10 < cutoff THEN now + 10 ELSE cutoff
       IN /\ phase' = IF release THEN "grant" ELSE "sleep"
          /\ wake' = IF release THEN now ELSE IF pending THEN revisit ELSE cutoff
    /\ UNCHANGED <<now,cutoff,seat>>

\* Earlier reports may interrupt the timer. Repeated polls within
\* one millisecond add only stuttering to an unchanged observation.
Tick ==
    /\ phase = "sleep" /\ now < wake
    /\ now' = now + 1
    /\ phase' \in (IF now' = wake THEN {"look"} ELSE {"look","sleep"})
    /\ UNCHANGED <<seat,cutoff,wake>>

Done == phase = "grant"
Step == Inspect \/ Decide \/ Publish \/ Tick
Spec == Init /\ [][Step \/ (Done /\ UNCHANGED vars)]_vars /\ WF_vars(Step)
Complete == <>Done
Protected == Done /\ now < cutoff => seat # "absent"
Bound ==
    /\ wake <= cutoff
    /\ (phase = "sleep" => now < wake)
    /\ (phase = "sleep" /\ seat = "absent" => wake <= now + 10)
NoEscape == ~(Done /\ cutoff = 20 /\ now = 20 /\ seat = "absent")
NoRevisit == ~(Done /\ cutoff = 60 /\ now = 40 /\ seat = "ordinary")
========================================================================
