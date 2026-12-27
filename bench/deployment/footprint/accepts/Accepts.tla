----------------------------- MODULE Accepts -----------------------------
EXTENDS Naturals
CONSTANTS Width, Slots, Fault
VARIABLES waiting, accepting, held, finished, stopping, free
vars == <<waiting, accepting, held, finished, stopping, free>>

(* After successful publication. Every slot has a queued peer. The app
   holds its replies until all handlers enter. Stop can preempt the wave. *)
Init == /\ waiting = Slots /\ accepting = 0 /\ held = 0 /\ finished = 0
        /\ stopping = FALSE /\ free = Width

Acquire == /\ ~stopping /\ waiting > 0 /\ free > 0
           /\ waiting' = waiting - 1 /\ accepting' = accepting + 1
           /\ free' = free - 1 /\ UNCHANGED <<held, finished, stopping>>

Dispatch == /\ ~stopping /\ accepting > 0
            /\ accepting' = accepting - 1 /\ held' = held + 1
            /\ free' = IF Fault = "late" THEN free ELSE free + 1
            /\ UNCHANGED <<waiting, finished, stopping>>

Stop == /\ ~stopping /\ stopping' = TRUE
        /\ UNCHANGED <<waiting, accepting, held, finished, free>>

CancelWait == /\ stopping /\ waiting > 0 /\ Fault # "strand"
              /\ waiting' = waiting - 1 /\ finished' = finished + 1
              /\ UNCHANGED <<accepting, held, stopping, free>>

CancelAccept == /\ stopping /\ accepting > 0
                /\ accepting' = accepting - 1 /\ finished' = finished + 1
                /\ free' = IF Fault = "leak" THEN free ELSE free + 1
                /\ UNCHANGED <<waiting, held, stopping>>

Finish == /\ stopping /\ held > 0 /\ held' = held - 1 /\ finished' = finished + 1
          /\ free' = IF Fault = "late" THEN free + 1 ELSE free
          /\ UNCHANGED <<waiting, accepting, stopping>>

Work == Acquire \/ Dispatch \/ CancelWait \/ CancelAccept \/ Finish
Next == Work \/ Stop \/ (finished = Slots /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)

Safe == /\ waiting + accepting + held + finished = Slots
        /\ free + accepting + (IF Fault = "late" THEN held ELSE 0) = Width
Progress == /\ <>(stopping \/ held = Slots)
            /\ (stopping ~> (finished = Slots))
==========================================================================
