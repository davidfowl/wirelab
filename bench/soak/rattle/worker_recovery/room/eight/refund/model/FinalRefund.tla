-------------------------- MODULE FinalRefund --------------------------
EXTENDS Naturals, FiniteSets
CONSTANTS Full, Mode
Workers == 1..2
Waves == 1..2
Budget == 2

VARIABLES wave, phase, free, prior, calls, busyAtCall, wrongOwner
vars == <<wave, phase, free, prior, calls, busyAtCall, wrongOwner>>
Init == /\ wave = <<1,1>> /\ phase = <<"new","new">> /\ free = Budget
        /\ prior = <<0,0>> /\ calls = <<0,0>> /\ busyAtCall = FALSE /\ wrongOwner = FALSE

\* Checked successors normally separate waves. One unit per upload.
Grant(w) ==
    /\ phase[w] = "new" /\ wave[w] \in Waves /\ free > 0
    /\ Mode = "overlap" \/ (\A j \in Workers : wave[j] >= wave[w])
    /\ phase' = [phase EXCEPT ![w] = "held"] /\ free' = free - 1
    /\ UNCHANGED <<wave, prior, calls, busyAtCall, wrongOwner>>

\* Client waits for all grants. Collect includes successful reply output.
Collect(w) ==
    /\ phase[w] = "held"
    /\ Mode = "early" \/ (\A j \in Workers : wave[j] > wave[w]
                              \/ (wave[j] = wave[w] /\ phase[j] # "new"))
    /\ phase' = [phase EXCEPT ![w] = "replied"]
    /\ UNCHANGED <<wave, free, prior, calls, busyAtCall, wrongOwner>>

\* One atomic fetch_add returns the old value to this worker.
Refund(w) ==
    /\ phase[w] = "replied"
    /\ prior' = [prior EXCEPT ![w] = free] /\ free' = free + 1
    /\ phase' = [phase EXCEPT ![w] = "refunded"]
    /\ UNCHANGED <<wave, calls, busyAtCall, wrongOwner>>

Cleanup(w) ==
    /\ Mode # "disabled" /\ (Full \/ Mode = "charge")
    /\ CASE Mode = "load" -> free = Budget
         [] Mode = "first" -> prior[w] = 0
         [] OTHER -> prior[w] + 1 = Budget

Finish(w) ==
    /\ phase[w] = "refunded"
    /\ calls' = IF Cleanup(w) THEN [calls EXCEPT ![wave[w]] = @ + 1] ELSE calls
    /\ wrongOwner' = (wrongOwner \/ (Cleanup(w) /\ prior[w] + 1 # Budget))
    /\ busyAtCall' = (busyAtCall \/ (Cleanup(w) /\ free # Budget))
    /\ phase' = [phase EXCEPT ![w] = "done"]
    /\ UNCHANGED <<wave, free, prior>>

\* A same-connection successor can complete only after local cleanup.
Successor(w) ==
    /\ phase[w] = "done"
    /\ \A j \in Workers : wave[j] > wave[w] \/
           (wave[j] = wave[w] /\ phase[j] \in {"replied", "refunded", "done"})
    /\ wave' = [wave EXCEPT ![w] = @ + 1]
    /\ phase' = [phase EXCEPT ![w] = "new"]
    /\ UNCHANGED <<free, prior, calls, busyAtCall, wrongOwner>>

Step == \E w \in Workers : Grant(w) \/ Collect(w) \/ Refund(w) \/ Finish(w) \/ Successor(w)
Done == wave = <<3,3>>
Next == Step \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Step)
Progress == <>Done

Ledger == free + Cardinality({w \in Workers : phase[w] \in {"held", "replied"}}) = Budget
PerWave == \A n \in Waves : (\A w \in Workers : wave[w] > n) =>
                calls[n] = (IF Full /\ Mode # "disabled" THEN 1 ELSE 0)
NoNewCharge == ~busyAtCall
LastOnly == ~wrongOwner
=========================================================================
