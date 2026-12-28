----------------------------- MODULE Assist -----------------------------
EXTENDS Naturals
CONSTANT Mode
VARIABLES left, owner, hint, sent, jobs, received
vars == <<left, owner, hint, sent, jobs, received>>

\* One quick batch, one waiting helper and a worker holding the watch.
\* Each pop returns the watch to the same slot before offering help.
Init == /\ left = 9 /\ owner = 1 /\ hint = TRUE
        /\ sent = 0 /\ jobs = <<0, 0>> /\ received = FALSE

Return(i) ==
    /\ owner = i /\ left > 0
    /\ owner' = 0 /\ left' = left - 1
    /\ jobs' = [jobs EXCEPT ![i] = @ + 1]
    /\ sent' = IF hint THEN sent + 1 ELSE sent
    /\ hint' = (Mode = "repeated")
    /\ UNCHANGED received

\* Even a late Look gives the helper permission to try, never ownership.
Look == /\ sent > 0 /\ ~received
        /\ received' = TRUE
        /\ jobs' = IF Mode = "copy" THEN [jobs EXCEPT ![2] = @ + 1] ELSE jobs
        /\ UNCHANGED <<left, owner, hint, sent>>

Take(i) == /\ owner = 0 /\ left > 0 /\ (i = 1 \/ received)
           /\ owner' = i
           /\ UNCHANGED <<left, hint, sent, jobs, received>>

Next == Look \/ (\E i \in {1, 2} : Take(i) \/ Return(i)) \/ UNCHANGED vars
Goal == /\ sent <= 1
        /\ left + jobs[1] + jobs[2] = 9
        /\ left = 9 \/ sent = 1
=========================================================================
