----------------------------- MODULE Reader -----------------------------
EXTENDS Naturals, FiniteSets
CONSTANT Mode
VARIABLES parked, jobs, pending, size, visits
vars == <<parked, jobs, pending, size, visits>>
Peers == {0, 1}
Workers == {0, 1}
None == 2
(* Two peers. Peer 0 already has read-ahead in its original reader.
   Peer 1 is bare after a first response. Both perform two visits.
   One byte per peer remains pending after the first of these visits. *)
Init ==
  /\ parked = Peers /\ jobs = [w \in Workers |-> None]
  /\ pending = [p \in Peers |-> IF p = 0 THEN p ELSE None]
  /\ size = [p \in Peers |-> IF p = 0 THEN 8192 ELSE 0]
  /\ visits = [p \in Peers |-> 0]

Take(w,p) ==
  /\ jobs[w] = None /\ p \in parked /\ visits[p] < 2
  /\ parked' = IF Mode = "copy" THEN parked ELSE parked \ {p}
  /\ jobs' = [jobs EXCEPT ![w] = p]
  /\ size' = [size EXCEPT ![p] = IF @ = 0 THEN 2048 ELSE @]
  /\ UNCHANGED <<visits, pending>>

Return(w,p) ==
  /\ jobs[w] = p
  /\ jobs' = [jobs EXCEPT ![w] = None]
  /\ parked' = parked \cup {p}
  /\ visits' = [visits EXCEPT ![p] = @ + 1]
  /\ pending' = [pending EXCEPT ![p] =
       IF visits[p] = 1 THEN None ELSE IF Mode = "swap" THEN 1-p ELSE p]
  /\ size' = [size EXCEPT ![p] =
       IF Mode = "drop" \/ (visits[p] = 1 /\ (@ # 2048 \/ Mode = "forget"))
       THEN 0 ELSE @]

Next == (\E w \in Workers, p \in Peers: Take(w,p) \/ Return(w,p)) \/ UNCHANGED vars

Goal ==
  /\ \A p \in Peers:
      /\ Cardinality({w \in Workers: jobs[w] = p}) + (IF p \in parked THEN 1 ELSE 0) = 1
      /\ pending[p] # None => pending[p] = p /\ size[p] > 0
      /\ visits[p] = 1 => pending[p] = p
      /\ visits[p] = 2 => pending[p] = None /\ size[p] = (IF p = 0 THEN 0 ELSE 2048)
  /\ size[0] + size[1] <= 8192 + 2048
==============================================================================
