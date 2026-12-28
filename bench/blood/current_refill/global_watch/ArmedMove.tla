---------------------------- MODULE ArmedMove ----------------------------
EXTENDS Naturals
CONSTANT Mode
VARIABLES remote, phase, idle, wake, epoch, released, snapshot, seen, retried, result
vars == <<remote, phase, idle, wake, epoch, released, snapshot, seen, retried, result>>

\* Start after A's successful offer at 1000 ms. B's grouped room is
\* full with no candidate; waiting is already published. B is the one
\* new idle candidate at 1010. A vacates at 1300; the refill is busy.
Init ==
    /\ remote \in BOOLEAN /\ phase = "inspect" /\ idle = FALSE /\ wake = "none"
    /\ epoch = 0 /\ released = 0 /\ snapshot = 0 /\ seen = 0
    /\ retried = FALSE /\ result = ""

\* Serialize snapshot and idle return under B's table lock. One wake
\* source suffices. A local vacancy can independently wake that poll.
Inspect ==
    /\ phase = "inspect" /\ phase' = "poll"
    /\ wake' = IF idle THEN "timer" ELSE "armed"
    /\ UNCHANGED <<remote, idle, epoch, released, snapshot, seen, retried, result>>
FirstIdle ==
    /\ ~idle /\ idle' = TRUE
    /\ wake' = IF wake = "armed" THEN "owed" ELSE wake
    /\ UNCHANGED <<remote, phase, epoch, released, snapshot, seen, retried, result>>
Notify ==
    /\ wake = "owed" /\ wake' = "bell"
    /\ UNCHANGED <<remote, phase, idle, epoch, released, snapshot, seen, retried, result>>
Resume ==
    /\ phase = "poll" /\ wake \in {"bell","timer"}
    /\ phase' = "awake" /\ seen' = released
    /\ UNCHANGED <<remote, idle, wake, epoch, released, snapshot, retried, result>>

\* A matching remote vacancy updates history independently of B's
\* table and gate. Keep the same-room case full through Inspect and
\* serialize its vacancy against the locked scan.
Release ==
    /\ idle /\ epoch = 0 /\ (remote \/ phase \in {"poll","awake"})
    /\ epoch' = 1 /\ released' = IF remote /\ Mode = "local" THEN 0 ELSE 1300
    /\ wake' = CASE ~remote /\ phase = "poll" -> "bell"
                  [] Mode = "lose" /\ wake = "owed" -> "none"
                  [] OTHER -> wake
    /\ UNCHANGED <<remote, phase, idle, snapshot, seen, retried, result>>
Refill ==
    /\ epoch = 1 /\ phase # "gate" /\ (remote \/ phase = "awake")
    /\ epoch' = 2
    /\ UNCHANGED <<remote, phase, idle, wake, released, snapshot, seen, retried, result>>

\* Read includes the full mirror scan. Follow only scans ending after
\* vacancy publication. Recheck history before committing and reread
\* it under the gate on retry. B remains idle for this age check.
Read ==
    /\ phase = "awake" /\ (epoch = 2 \/ (epoch = 0 /\ remote))
    /\ phase' = "gate" /\ snapshot' = epoch
    /\ seen' = IF Mode = "cached" THEN seen ELSE released
    /\ UNCHANGED <<remote, idle, wake, epoch, released, retried, result>>
Check ==
    LET stale == snapshot # epoch /\ Mode # "skipEpoch"
        moved == IF seen > 1000 THEN seen ELSE 1000
    IN /\ phase = "gate" /\ epoch # 0
       /\ phase' = IF stale THEN "awake" ELSE "done"
       /\ retried' = (retried \/ stale)
       /\ result' = IF stale THEN "" ELSE
             IF moved >= 1010 /\ 1360-1010 < 925 THEN "wait" ELSE "notice"
       /\ UNCHANGED <<remote, idle, wake, epoch, released, snapshot, seen>>
Next == Inspect \/ FirstIdle \/ Notify \/ Resume \/ Release \/ Refill \/ Read \/ Check
        \/ UNCHANGED vars
Goal ==
    /\ phase = "poll" /\ idle => wake \in {"timer","owed","bell"}
    /\ phase = "done" => epoch = 2 /\ snapshot = 2 /\ result = "wait"
    /\ Mode = "delay" => ~(epoch = 2 /\ wake = "owed")
    /\ Mode = "timer" => ~(result = "wait" /\ wake = "timer")
    /\ Mode = "retry" => ~(result = "wait" /\ retried /\ wake = "bell")
    /\ Mode = "localWake" => ~(result = "wait" /\ ~remote /\ wake = "bell")
============================================================================
