--------------------------- MODULE LiveBuffer ---------------------------
EXTENDS Naturals
CONSTANT Fault
N == 8
Readers == 20

\* Cumulative counts. A step advances one upload from the previous phase.
VARIABLES grant, copied, gets, probe, sent, read, summed, written, refund, nextGet
uploads == <<grant, copied, sent, read, summed, written, refund, nextGet>>
vars == <<uploads, gets, probe>>
Charged == grant - refund
Paused == copied - read
Live == copied - summed

Init == /\ grant = 0 /\ copied = 0 /\ sent = 0 /\ read = 0
        /\ summed = 0 /\ written = 0 /\ refund = 0 /\ nextGet = 0
        /\ gets = 0 /\ probe = "waiting"

Grant == /\ grant < N /\ grant' = grant + 1
         /\ UNCHANGED <<copied, gets, probe, sent, read, summed, written, refund, nextGet>>
Copy == /\ grant = N /\ copied < N /\ copied' = copied + 1
        /\ UNCHANGED <<grant, gets, probe, sent, read, summed, written, refund, nextGet>>

Ready == IF Fault = "credit" THEN Charged = N ELSE Paused = N
Get == /\ Ready /\ gets < Readers /\ gets' = gets + 1
       /\ UNCHANGED <<uploads, probe>>

Begin == /\ probe = "waiting" /\ gets = Readers /\ Ready
         /\ probe' = "active" /\ UNCHANGED <<uploads, gets>>
Finish == /\ probe = "active" /\ (Fault # "barrier" \/ read = N)
          /\ probe' = "finished" /\ UNCHANGED <<uploads, gets>>

Tail == /\ probe = "finished" \/ (Fault = "early" /\ probe = "active")
        /\ sent < N /\ sent' = sent + 1
        /\ UNCHANGED <<grant, copied, gets, probe, read, summed, written, refund, nextGet>>
Consume == /\ read < sent /\ read' = read + 1
           /\ UNCHANGED <<grant, copied, gets, probe, sent, summed, written, refund, nextGet>>
Checksum == /\ summed < read /\ summed' = summed + 1
            /\ UNCHANGED <<grant, copied, gets, probe, sent, read, written, refund, nextGet>>
Reply == /\ written < summed /\ written' = written + 1
         /\ UNCHANGED <<grant, copied, gets, probe, sent, read, summed, refund, nextGet>>
Refund == /\ refund < written /\ refund' = refund + 1
          /\ UNCHANGED <<grant, copied, gets, probe, sent, read, summed, written, nextGet>>
Successor == /\ written = N /\ nextGet < refund /\ nextGet' = nextGet + 1
             /\ UNCHANGED <<grant, copied, gets, probe, sent, read, summed, written, refund>>

Again == /\ probe = "finished"
         /\ IF Fault = "zero" THEN Paused = 0 ELSE nextGet = N /\ Charged = 0
         /\ probe' = "again" /\ UNCHANGED <<uploads, gets>>

Step == Grant \/ Copy \/ Get \/ Begin \/ Finish \/ Tail \/ Consume
        \/ Checksum \/ Reply \/ Refund \/ Successor \/ Again
Done == probe = "again"
Next == Step \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Step)
Progress == <>Done

Accounting == Paused <= Live /\ Live <= Charged /\ Charged <= N
AllHeld == probe = "active" => Paused = N /\ Live = N /\ Charged = N /\ gets = Readers
Withheld == probe = "active" => sent = 0
Recovered == /\ (nextGet = N => Live = 0 /\ Paused = 0 /\ Charged = 0)
             /\ (Done => nextGet = N)
=========================================================================
