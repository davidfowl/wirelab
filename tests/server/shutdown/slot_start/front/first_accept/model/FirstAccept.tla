------------------------- MODULE FirstAccept -------------------------
EXTENDS Naturals, Sequences
CONSTANT Fault
VARIABLES registered, pool, signals, stopped, onStack, phase
vars == <<registered, pool, signals, stopped, onStack, phase>>
Workers == 1..registered

\* Project the synchronous setup prefix. At two registrations, constructing
\* Task.WhenAll can still fail. Only its success permits an accept.
Init == /\ registered \in 0..2
        /\ pool \in BOOLEAN /\ (pool => registered = 2)
        /\ signals = <<>> /\ stopped = FALSE /\ onStack = FALSE
        /\ phase = [i \in Workers |-> "waiting"]

First == /\ Len(signals) = 0
         /\ signals' = <<pool \/ (Fault = "early" /\ registered = 2)>>
         /\ onStack' \in (IF registered > 0 THEN BOOLEAN ELSE {FALSE})
         /\ UNCHANGED <<registered, pool, stopped, phase>>

Second == /\ Len(signals) = 1 /\ ~onStack
          /\ ~(Fault = "skip" /\ pool /\ stopped)
          /\ signals' = Append(signals, pool \/ (Fault = "flip" /\ registered = 2))
          /\ UNCHANGED <<registered, pool, stopped, onStack, phase>>

Stop == /\ ~stopped /\ stopped' = TRUE
        /\ UNCHANGED <<registered, pool, signals, onStack, phase>>

\* The first test of the two cancellation flags is one observation.
\* A pending accept already releases the caller. Its completion is outside
\* the synchronous path. The other two outcomes can stay on the stack.
Resume(i) ==
    /\ i <= Len(signals) /\ phase[i] = "waiting"
    /\ \E p \in IF ~signals[i] \/ stopped THEN {"exit"}
                ELSE {"pending", "socket", "retry"} :
        /\ phase' = [phase EXCEPT ![i] = p]
        /\ onStack' = (onStack /\ p \in {"socket", "retry"})
    /\ UNCHANGED <<registered, pool, signals, stopped>>

Defer(i) == i = 1 /\ Fault # phase[i]
Yield(i) == /\ phase[i] \in {"socket", "retry"} /\ Defer(i)
            /\ phase' = [phase EXCEPT ![i] = "posted"]
            /\ onStack' = FALSE
            /\ UNCHANGED <<registered, pool, signals, stopped>>

\* The first externally callable step (application work or host timer).
Dispatch(i) ==
    /\ phase[i] = "posted" \/ (phase[i] \in {"socket", "retry"} /\ ~Defer(i))
    /\ phase' = [phase EXCEPT ![i] = "dispatch"]
    /\ UNCHANGED <<registered, pool, signals, stopped, onStack>>

Step == First \/ Second \/ Stop \/ (\E i \in Workers : Resume(i) \/ Yield(i) \/ Dispatch(i))
Done == Len(signals) = 2 /\ (\A i \in Workers : phase[i] \in {"exit", "pending", "dispatch"})
Next == Step \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Step)
Progress == <>Done

Committed == /\ (Len(signals) > 0 => signals[1] = pool)
             /\ (\A i \in Workers : phase[i] \notin {"waiting", "exit"} => pool)
Agreement == Len(signals) = 2 => signals[1] = signals[2]
OffStack == onStack => phase[1] # "dispatch"
=======================================================================
