--------------------------- MODULE GuardStamp ---------------------------
EXTENDS Naturals
CONSTANT Mode
VARIABLES clock, owner, since, worker, phase, observed, now, offered,
          retry, changed, fault
vars == <<clock, owner, since, worker, phase, observed, now, offered,
          retry, changed, fault>>

\* One local worker, one watchdog and at most one retry. Each tick
\* spans WATCH_NS. Equal-time samples are possible, no clock wrap.
\* Values 1..3 of worker are local quick-pop samples taken while
\* holding the aside mutex. The initial watch may have stamp zero.
Idle == 0
Whole == 4
Refreshed == 5
Returned == 6
Init == /\ clock = 1 /\ owner = "aside" /\ since \in 0..1 /\ worker = Idle
        /\ phase = "load" /\ observed = 0 /\ now = 0 /\ offered = 0
        /\ retry = FALSE /\ changed = FALSE /\ fault = "none"

Tick == /\ clock < 3 /\ clock' = clock + 1
        /\ UNCHANGED <<owner, since, worker, phase, observed, now, offered,
                       retry, changed, fault>>

\* Quick refresh or transfer the entire watch. A whole-watch return
\* publishes after the worker releases ownership. No second local turn.
Local ==
    /\ worker = Idle /\ owner = "aside"
    /\ \/ /\ worker' = clock /\ UNCHANGED <<since, owner>>
       \/ /\ worker' = Whole /\ owner' = "local" /\ since' = 0
    /\ UNCHANGED <<clock, phase, observed, now, offered, retry, changed, fault>>

Publish ==
    /\ worker \in 1..Whole
    /\ since' = IF worker = Whole THEN clock ELSE worker
    /\ owner' = "aside" /\ worker' = (IF worker = Whole THEN Returned ELSE Refreshed)
    /\ changed' = TRUE
    /\ UNCHANGED <<clock, phase, observed, now, offered, retry, fault>>

\* Split the atomic load from the later age check. Model a qualifying
\* sample only. Taking an ineligible sample and sleeping is omitted.
Load ==
    /\ phase = "load" /\ (since # 0 \/ Mode = "zero")
    /\ observed' = since /\ phase' = "age" /\ changed' = FALSE
    /\ UNCHANGED <<clock, owner, since, worker, now, offered, retry, fault>>

Age ==
    /\ phase = "age" /\ (clock >= observed + 1 \/ Mode = "early")
    /\ now' = clock /\ phase' = "choose"
    /\ UNCHANGED <<clock, owner, since, worker, observed, offered, retry, changed, fault>>

\* The same watchdog may offer once when a worker is free. This CAS
\* is outside the mutex. Only failure falls through to the claim.
Offer ==
    LET won == since = observed
    IN /\ phase = "choose" /\ observed # offered
       /\ since' = IF won THEN now ELSE since
       /\ offered' = IF won THEN now ELSE offered
       /\ phase' = IF won THEN "offered" ELSE "claim"
       /\ UNCHANGED <<clock, owner, worker, observed, now, retry, changed, fault>>

Ready == phase \in {"choose", "claim"}

\* Mutant: CAS first, then acquire the mutex separately. A local
\* publication can replace the cleared stamp before the transfer.
Reserve ==
    /\ Mode = "outside" /\ Ready /\ since = observed
    /\ since' = 0 /\ phase' = "reserved"
    /\ UNCHANGED <<clock, owner, worker, observed, now, offered, retry, changed, fault>>

Take ==
    LET reserved == phase = "reserved"
        take == owner = "aside" /\ (reserved \/ Mode = "always" \/ since = observed)
        current == IF reserved THEN since = 0 ELSE since = observed
    IN /\ (Ready \/ reserved) /\ (Mode # "outside" \/ reserved \/ since # observed)
       /\ worker \in {Idle, Whole, Refreshed, Returned}
       /\ owner' = IF take THEN "guard" ELSE owner
       /\ since' = IF take \/ Mode = "clear" THEN 0 ELSE since
       /\ phase' = IF take THEN "taken" ELSE IF owner = "local" THEN "absent" ELSE "refused"
       /\ fault' = IF take /\ ~current THEN "stale transfer"
                   ELSE IF ~take /\ (owner' # owner \/ since' # since)
                        THEN "damaged refusal" ELSE "none"
       /\ UNCHANGED <<clock, worker, observed, now, offered, retry, changed>>

Retry ==
    /\ phase \in {"refused", "absent", "offered"} /\ ~retry
    /\ phase' = "load" /\ retry' = TRUE
    /\ UNCHANGED <<clock, owner, since, worker, observed, now, offered, changed, fault>>

Next == Tick \/ Local \/ Publish \/ Load \/ Age \/ Offer \/ Reserve
        \/ Take \/ Retry \/ UNCHANGED vars

Goal ==
    /\ fault = "none"
    /\ (owner # "aside" => since = 0)
    /\ (owner = "guard" => phase = "taken" /\ now >= observed + 1 /\ observed # 0)
    \* Reachability controls. A stamp is not a generation number.
    /\ (Mode = "fresh" => ~(phase = "taken" /\ ~changed))
    /\ (Mode = "equal" => ~(phase = "taken" /\ changed))
    /\ (Mode = "quick" => ~(phase = "refused" /\ worker = Refreshed /\ since > observed))
    /\ (Mode = "whole" => ~(phase = "refused" /\ worker = Returned /\ since > observed))
    /\ (Mode = "retry" => ~(phase = "taken" /\ retry /\ offered = 0))
    /\ (Mode = "offer" => ~(phase = "taken" /\ retry /\ observed = offered))
===========================================================================
