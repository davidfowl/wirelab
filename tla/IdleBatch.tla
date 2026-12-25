--------------------------- MODULE IdleBatch ---------------------------
EXTENDS Naturals
CONSTANTS Slots, Fault
VARIABLES idle, pending, busy, closing, leaving, released, admitted
vars == <<idle, pending, busy, closing, leaving, released, admitted>>

\* A single client is in the listen queue. All original peers have been
\* idle long enough. Count peers by state, without distinguishing identities.
Init == /\ idle = Slots /\ pending = 0 /\ busy = 0
        /\ closing = 0 /\ leaving = 0 /\ released = 0 /\ admitted = FALSE

\* One watcher. A scan succeeds in selecting a full batch. The pending
\* count is the number of claims whose read outcomes are not yet known.
Batch(n) == IF n < 8 THEN 1 ELSE IF n >= 256 THEN 32 ELSE n \div 8
\* Each worker in leaving has performed only the first step of Release.
\* Normally a vacancy is already visible. The freeLast control clears
\* Retiring first, exposing a window with no mark and no vacancy.
Vacancies == released + (IF Fault = "freeLast" THEN 0 ELSE leaving)
Scan == /\ ~admitted /\ Vacancies = 0 /\ idle > 0
        /\ (Fault = "old" \/ pending = 0)
        /\ (Fault \in {"old", "forgetClosing"} \/ closing = 0)
        /\ (Fault # "neverRetry" \/ busy = 0)
        /\ idle' = idle - Batch(idle)
        /\ pending' = pending + Batch(idle)
        /\ UNCHANGED <<busy, closing, leaving, released, admitted>>

\* A positive read wins even if cancellation was requested. A cancelled
\* read instead closes input, but its worker still holds the slot.
Data == /\ pending > 0 /\ pending' = pending - 1 /\ busy' = busy + 1
        /\ UNCHANGED <<idle, closing, leaving, released, admitted>>
Cancel == /\ pending > 0 /\ pending' = pending - 1 /\ closing' = closing + 1
          /\ UNCHANGED <<idle, busy, leaving, released, admitted>>

\* A worker can clear its mark and return to accepting only after
\* publishing a vacancy. Another scan can run between these two steps.
BeginRelease == /\ closing > 0 /\ closing' = closing - 1 /\ leaving' = leaving + 1
                /\ UNCHANGED <<idle, pending, busy, released, admitted>>
EndRelease == /\ leaving > 0 /\ leaving' = leaving - 1 /\ released' = released + 1
              /\ UNCHANGED <<idle, pending, busy, closing, admitted>>
Accept == /\ released > 0 /\ ~admitted /\ admitted' = TRUE
          /\ UNCHANGED <<idle, pending, busy, closing, leaving, released>>

Done == busy = Slots \/ (admitted /\ pending = 0 /\ closing = 0 /\ leaving = 0)
Work == Scan \/ Data \/ Cancel \/ BeginRelease \/ EndRelease \/ Accept
Next == Work \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)

Accounting == /\ idle + pending + busy + closing + leaving + released = Slots
              /\ (admitted => released > 0)
\* The socket test's one-arrival bound, including every unresolved read
\* that could still close. Deliberately independent of the scan formula.
OneArrival == pending + closing + leaving + released <= (IF Slots < 8 THEN 1 ELSE Slots \div 8)
Progress == <>Done
========================================================================
