------------------------------ MODULE Accept ------------------------------
EXTENDS Naturals
CONSTANT Fault
VARIABLES phase, stop, ticks, again, worker, wake, head
ctl == <<phase, stop, ticks, again>>
vars == <<ctl, worker, wake, head>>
Init == /\ phase = "live" /\ stop = FALSE /\ ticks = 2 /\ again = FALSE
        /\ worker = "new" /\ wake = FALSE /\ head = "waiting"
HasFd == phase \in {"live", "retiring"}
Draining == phase \in {"explicit", "timeout", "joined"}
Idle == worker = "done" /\ head # "waiting"

\* Take and Detach use the same mutex. The worker may get the fd before
\* removal, even if it returns the accepted peer after publication.
Move(w) == worker' = w /\ UNCHANGED <<ctl, wake, head>>
Arm == worker = "new" /\ Fault # "lateArm" /\ Move("armed")
Gate == /\ worker \in {"armed", "retry"} \/ (worker = "new" /\ Fault = "lateArm")
        /\ Move(IF phase = "live" THEN "ready" ELSE "done")
Take == worker = "ready" /\ (HasFd \/ (Fault = "steal" /\ phase = "prepared")) /\ Move("won")
Settle == worker = "won" /\ Move(IF phase = "prepared" THEN "delayed" ELSE "peer")
Finish == worker \in {"peer", "delayed"} /\ Move("done")
Empty == worker = "ready" /\ Move(IF HasFd THEN "empty" ELSE "done")
Recheck == /\ worker = "empty"
           /\ Move(IF phase # "live" THEN "done"
                   ELSE IF Fault = "lateArm" THEN "unarmed" ELSE "parking")
LateArm == worker = "unarmed" /\ Move("parking")
Park == worker = "parking" /\ Move(IF wake THEN "latched" ELSE "asleep")
Retry == /\ worker \in {"latched", "asleep"} /\ wake
         /\ worker' = IF Fault = "skip" THEN "parking" ELSE "retry"
         /\ wake' = FALSE /\ UNCHANGED <<ctl, head>>

Phase(p) == phase' = p /\ UNCHANGED <<stop, ticks, again, worker, wake, head>>
Prepare == phase = "live" /\ Phase("retiring")
RequestStop == /\ ~Draining /\ ~stop /\ stop' = TRUE
               /\ phase' = IF phase = "live" THEN "retiring" ELSE phase
               /\ UNCHANGED <<ticks, again, worker, wake, head>>
Detach == phase = "retiring" /\ Phase("detached")
Notify == /\ phase = "detached" /\ phase' = "nudged"
          /\ wake' = (worker \in {"parking", "asleep"} \/
                      (Fault # "lateArm" /\ worker \in {"armed", "ready", "empty"}))
          /\ head' = IF Fault = "both" THEN "closed" ELSE head
          /\ UNCHANGED <<stop, ticks, again, worker>>
Publish == phase = "nudged" /\ Phase("prepared")
\* Preparation charges even the time spent handing back the descriptor.
Tick == /\ phase # "live" /\ ~Draining /\ ~stop /\ ticks > 0 /\ ticks' = ticks - 1
        /\ UNCHANGED <<phase, stop, again, worker, wake, head>>
Repeat == /\ phase = "prepared" /\ ~again /\ again' = TRUE
          /\ ticks' = IF Fault = "renew" THEN 2 ELSE ticks
          /\ UNCHANGED <<phase, stop, worker, wake, head>>
Drain == /\ phase = "prepared" /\ (stop \/ ticks = 0 \/ Idle)
         /\ Phase(IF stop /\ ~(Fault = "priority" /\ ticks = 0) THEN "explicit"
                  ELSE IF Idle THEN "joined" ELSE "timeout")

\* Another slot holds an incomplete head. Its last byte can arrive in
\* preparation. Only actual stop or expiry interrupts this wait.
Peer == /\ phase = "prepared" /\ ~stop /\ head = "waiting" /\ head' = "reply"
        /\ UNCHANGED <<ctl, worker, wake>>
Interrupt == /\ Draining /\ head = "waiting" /\ head' = "closed"
             /\ UNCHANGED <<ctl, worker, wake>>
Work == Arm \/ Gate \/ Take \/ Settle \/ Finish \/ Empty \/ Recheck \/ LateArm \/ Park
        \/ Retry \/ Prepare \/ RequestStop \/ Detach \/ Notify \/ Publish
        \/ Tick \/ Repeat \/ Drain \/ Peer \/ Interrupt
Done == Draining /\ Idle
Spec == Init /\ [][Work \/ (Done /\ UNCHANGED vars)]_vars /\ WF_vars(Work)
Progress == <>Done
NoLost == (worker = "asleep" /\ (phase \in {"nudged", "prepared"} \/ Draining)) => wake
Separate == head = "closed" => Draining
Priority == (Draining /\ stop) => phase = "explicit"
NoRenewal == [][ticks' <= ticks]_vars
Ownership == [][(worker # "won" /\ worker' = "won") => HasFd]_vars

\* Ask TLC for a wake before Park and an existing peer served after detach.
NoLatch == worker # "latched"
NoOverlap == ~(phase = "prepared" /\ worker = "delayed" /\ head = "reply")
=============================================================================
