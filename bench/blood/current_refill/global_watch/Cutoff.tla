--------------------------- MODULE Cutoff ---------------------------
EXTENDS Naturals
CONSTANT Mode
VARIABLES now, starts, ready, lost, replied
vars == <<now, starts, ready, lost, replied>>

\* Two clients. Each starts two sleeps, then attempts its last send.
\* Give the listener zero cost after any one such attempt.
Clients == 1..2
Deadline == 4
Init == /\ now = 0 /\ starts = <<0,0>> /\ ready = <<0,0>>
        /\ lost = FALSE /\ replied = FALSE

Start(c) == /\ starts[c] < 2 /\ ready[c] <= now
            /\ starts' = [starts EXCEPT ![c] = @ + 1]
            /\ ready' = [ready EXCEPT ![c] = now + (IF Mode = "skip" THEN 0 ELSE 1)]
            /\ UNCHANGED <<now, lost, replied>>
Serve(c) == /\ (Mode = "evict" \/ (starts[c] = 2 /\ ready[c] <= now))
            /\ replied' = TRUE
            /\ UNCHANGED <<now, starts, ready, lost>>
\* Inspect at the cutoff before any actions stamped exactly now.
Tick == /\ now < Deadline
        /\ now' = now + 1
        /\ lost' = (lost \/ (now' >= Deadline - 2 /\
                     IF Mode = "one" THEN \E c \in Clients : starts[c] <= now' + 2 - Deadline
                     ELSE \A c \in Clients : starts[c] <= now' + 2 - Deadline))
        /\ UNCHANGED <<starts, ready, replied>>
Next == IF replied \/ now = Deadline THEN UNCHANGED vars
        ELSE Tick \/ (\E c \in Clients : Start(c) \/ Serve(c))
Goal == ~(lost /\ replied /\ now < Deadline)
============================================================================
