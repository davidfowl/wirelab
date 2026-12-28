----------------------------- MODULE Eighth -----------------------------
EXTENDS Naturals, FiniteSets
CONSTANT Mode
VARIABLES prefix, now, live, eighth, admitted, verified, passed
vars == <<prefix, now, live, eighth, admitted, verified, passed>>

\* #303, eighth.md. Eight original sockets have replied once. The
\* 300 ms settle has elapsed. At t=0 one new connection queues, without
\* occupying a service slot. No other arrival, timeout, failure or exit.
Seats == 1..8
Deadline == 1000
Release == 1050
Times == {0, Deadline - 1, Deadline, Release - 1, Release, Release + 1}
Unverified == Release + 2
Pending == IF eighth = "prefix" THEN Seats ELSE 1..7
Occupancy == Cardinality(live) + (IF admitted THEN 1 ELSE 0)

Init == /\ prefix \in BOOLEAN /\ now = 0 /\ live = Seats
        /\ eighth = IF prefix THEN "prefix" ELSE "silent"
        /\ admitted = FALSE /\ verified = Unverified /\ passed = FALSE

\* Representative integer ms around each boundary. Server and client
\* steps can take zero time or be delayed. No fairness assumption.
Tick == /\ now' \in {t \in Times: t > now}
        /\ UNCHANGED <<prefix, live, eighth, admitted, verified, passed>>

\* The first seven suffixes stay withheld for this entire observation.
\* For slot eight, distinguish a complete request from committing its
\* closing reply. A client can verify that reply after the slot is free.
Finish == /\ eighth = "prefix" /\ now >= Release
          /\ eighth' = "complete"
          /\ UNCHANGED <<prefix, now, live, admitted, verified, passed>>
Commit == /\ eighth = "complete" /\ eighth' = "answered"
          /\ UNCHANGED <<prefix, now, live, admitted, verified, passed>>

\* The silent slot is already eligible. The other case needs its reply.
\* We allow prompt release without modeling grace, polls or EOF latency.
Retire(i) ==
    /\ ~admitted /\ live = Seats
    /\ IF i = 8 THEN eighth \in {"silent", "answered"} \/ Mode = "early"
       ELSE Mode = "wrong" /\ ~prefix
    /\ live' = live \ {i}
    /\ UNCHANGED <<prefix, now, eighth, admitted, verified, passed>>

Admit == /\ ~admitted /\ (Cardinality(live) < 8 \/ (Mode = "extra" /\ prefix))
         /\ admitted' = TRUE
         /\ UNCHANGED <<prefix, now, live, eighth, verified, passed>>
Verify == /\ admitted /\ verified = Unverified /\ verified' = now
          /\ passed' = (now < Deadline \/ (Mode = "inclusive" /\ now = Deadline))
          /\ UNCHANGED <<prefix, now, live, eighth, admitted>>
Next == Tick \/ Finish \/ Commit \/ (\E i \in Seats: Retire(i))
        \/ Admit \/ Verify \/ UNCHANGED vars

Goal ==
    /\ Occupancy <= 8 /\ Pending \subseteq live
    /\ (eighth = "complete" => 8 \in live)
    /\ (verified # Unverified => admitted /\ verified <= now)
    /\ passed = (verified < Deadline)
    /\ (prefix /\ now < Release => live = Seats /\ ~admitted)
    /\ (prefix => ~passed)
    \* Reachable schedules, not obligations to make progress.
    /\ (Mode = "prompt" => ~(~prefix /\ passed /\ verified = Deadline - 1))
    /\ (Mode = "boundary" => ~(~prefix /\ verified = Deadline /\ ~passed))
    /\ (Mode = "blocked" => ~(prefix /\ now = Deadline /\ ~admitted))
    /\ (Mode = "later" => ~(prefix /\ verified = Release /\ ~passed))
==========================================================================
