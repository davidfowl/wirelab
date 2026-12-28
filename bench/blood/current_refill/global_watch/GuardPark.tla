--------------------------- MODULE GuardPark ---------------------------
EXTENDS Naturals
CONSTANT Mode
VARIABLES phase, asleep, bell, owner, since, serial, notice, over, closing
vars == <<phase, asleep, bell, owner, since, serial, notice, over, closing>>

\* One armed dog poller. start_watch installed the initial watch with a
\* zero stamp and no wake. Model two later set_aside calls by workers.
\* Positive stamps name publications, not real times. Only zero matters
\* to the parking policy. No cancellation, poll errors or watchdog work.
Init == /\ phase = "loop" /\ asleep = FALSE /\ bell = FALSE
        /\ owner = "aside" /\ since = 0 /\ serial = 0
        /\ notice = <<"idle", "idle">> /\ over = FALSE /\ closing = FALSE

\* guard_open. The two loads after asleep.store are separate. A positive
\* stamp keeps the existing finite wait or watchdog turn (abstracted by
\* timed). A failed recheck skips the indefinite wait but resets asleep.
Loop == /\ phase = "loop" /\ phase' = IF over THEN "exit" ELSE "load"
        /\ UNCHANGED <<asleep, bell>>
Load == /\ phase = "load" /\ phase' = IF since = 0 THEN "announce" ELSE "timed"
        /\ UNCHANGED <<asleep, bell>>
Announce == /\ phase = "announce" /\ phase' = "stamp"
            /\ asleep' = (Mode # "late") /\ UNCHANGED bell
Stamp == /\ phase = "stamp"
         /\ phase' = IF since = 0 \/ Mode = "skip" THEN "stop" ELSE "reset"
         /\ UNCHANGED <<asleep, bell>>
Stop == /\ phase = "stop" /\ phase' = IF over THEN "reset" ELSE "armed"
        /\ asleep' = (asleep \/ Mode = "late") /\ UNCHANGED bell
Park == /\ phase = "armed" /\ phase' = "poll" /\ UNCHANGED <<asleep, bell>>
Wake == /\ phase = "poll" /\ bell /\ phase' = "reset"
        /\ bell' = FALSE /\ UNCHANGED asleep
Reset == /\ phase = "reset" /\ phase' = "loop"
         /\ asleep' = FALSE /\ UNCHANGED bell
Timed == /\ phase = "timed" /\ phase' = "loop"
         /\ bell' = FALSE /\ UNCHANGED asleep
Guard == /\ Loop \/ Load \/ Announce \/ Stamp \/ Stop \/ Park \/ Wake \/ Reset \/ Timed
         /\ UNCHANGED <<owner, since, serial, notice, over, closing>>

\* One mutex protects the watch and since. After release, even the
\* first publisher's swap or wake may lag behind a new publication.
Take == /\ owner = "aside" /\ owner' = "worker" /\ since' = 0
        /\ UNCHANGED <<phase, asleep, bell, serial, notice, over, closing>>
Publish == /\ owner = "worker" /\ serial < 2 /\ serial' = serial + 1
           /\ owner' = "aside" /\ since' = serial'
           /\ notice' = [notice EXCEPT ![serial'] = "swap"]
           /\ UNCHANGED <<phase, asleep, bell, over, closing>>
Swap(i) ==
    /\ notice[i] = "swap" /\ asleep' = FALSE
    /\ notice' = [notice EXCEPT ![i] = IF asleep THEN "ring" ELSE "done"]
    /\ UNCHANGED <<phase, bell, owner, since, serial, over, closing>>

\* close_watch sets the sticky over flag before its unconditional ring.
Close == /\ owner = "worker" /\ owner' = "closed" /\ over' = TRUE
         /\ closing' = (Mode # "noClose")
         /\ UNCHANGED <<phase, asleep, bell, since, serial, notice>>

\* Sticky and coalescing: a successful wake remains until consumed.
Signal(mutant) == bell \/ Mode # mutant \/ phase = "poll"
Ring(i) ==
    /\ notice[i] = "ring" /\ notice' = [notice EXCEPT ![i] = "done"]
    /\ bell' = IF Mode = "stale" /\ since # i THEN bell ELSE Signal("pulse")
    /\ UNCHANGED <<phase, asleep, owner, since, serial, over, closing>>
CloseRing == /\ closing /\ closing' = FALSE /\ bell' = Signal("pulseClose")
             /\ UNCHANGED <<phase, asleep, owner, since, serial, notice, over>>
Notify == CloseRing \/ (\E i \in 1..2: Swap(i) \/ Ring(i))
Next == Guard \/ Take \/ Publish \/ Close \/ Notify \/ UNCHANGED vars

Needed == phase = "poll" /\ (since # 0 \/ over)
Pending == closing \/ (\E i \in 1..2: notice[i] = "ring" \/ (notice[i] = "swap" /\ asleep))
Goal ==
    /\ Needed => bell \/ Pending
    /\ (owner # "aside" => since = 0)
    /\ (Mode = "delayed" => ~(phase = "poll" /\ since = 2 /\ ~bell /\ ~asleep
                              /\ notice = <<"ring", "done">>))
    /\ (Mode = "sticky" => ~(phase = "armed" /\ since = 1 /\ bell /\ ~Pending))
    /\ (Mode = "closing" => ~(phase = "poll" /\ over /\ closing /\ ~bell))
    /\ (Mode = "recheck" => ~(phase = "reset" /\ over /\ closing /\ asleep /\ ~bell))

\* The invariant permits a pending wake. Eventual return additionally
\* needs scheduled notification and a responsive guard. The number of
\* pending steps is finite. No fairness for publishing or taking a watch,
\* and no latency guarantee. Suppressing notification fairness is a control.
Spec == Init /\ [][Next]_vars /\ WF_vars(Guard)
        /\ (Mode = "unfair" \/ WF_vars(Notify))
Progress == (Needed ~> (phase # "poll")) /\ (over ~> (phase = "exit"))
===========================================================================
