---------------------------- MODULE Snapshot ----------------------------
EXTENDS Naturals, Sequences
CONSTANT Fault
VARIABLES order, written, lines, partial, available, sampled, count, whole, stolen, first
stream == <<order, written>>
pipe == <<lines, partial, available>>
snapshot == <<sampled, count, whole>>
vars == <<stream, pipe, snapshot, stolen, first>>

\* After "draining", the three reports can reach the pipe in any order.
\* Writer 2 can report either outcome despite its complete socket reply.
Init == /\ order \in {<<1,2,3>>, <<1,3,2>>, <<2,1,3>>, <<2,3,1>>, <<3,1,2>>, <<3,2,1>>}
        /\ written \in BOOLEAN
        /\ lines = <<>> /\ partial = 0 /\ available = 0
        /\ sampled = FALSE /\ count = 0 /\ whole = <<>>
        /\ stolen = FALSE /\ first = 0

\* Include LF. No interleaving within a line. One byte permits a snapshot
\* at any fragment boundary. A complete line enters the FIFO only at LF.
Width(i) == IF i = 2 /\ written THEN 10 ELSE 14
Index == Len(lines) + (IF stolen THEN 2 ELSE 1)
Emit == /\ first = 0 /\ Index <= 3
        /\ LET i == order[Index] IN
           IF partial + 1 = Width(i)
           THEN /\ lines' = Append(lines, i) /\ partial' = 0
           ELSE /\ lines' = lines /\ partial' = partial + 1
        /\ available' = available + 1
        /\ UNCHANGED <<stream, snapshot, stolen, first>>

\* The analyst sees only count. TLC retains whole as ground truth.
Sample == /\ ~sampled /\ sampled' = TRUE
          /\ count' = available /\ whole' = lines
          /\ UNCHANGED <<stream, pipe, stolen, first>>

Steal == /\ first = 0 /\ Fault = "other" /\ sampled /\ ~stolen /\ lines # <<>>
         /\ stolen' = TRUE /\ lines' = Tail(lines)
         /\ available' = available - Width(Head(lines))
         /\ UNCHANGED <<stream, partial, snapshot, first>>

Observe == /\ first = 0 /\ sampled /\ lines # <<>> /\ first' = Head(lines)
           /\ UNCHANGED <<stream, pipe, snapshot, stolen>>

Done == first # 0
Step == Emit \/ Sample \/ Steal \/ Observe
Next == Step \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Step)
Progress == <>Done

Enough == count >= Width(first) - (IF Fault = "omitLF" THEN 1 ELSE 0)
Queued == (Done /\ Enough) => (\E k \in 1..Len(whole) : whole[k] = first)
NoEmptyTwo == ~(first = 2 /\ written /\ count = 0)
NoEmptyThree == ~(first = 3 /\ written /\ count = 0)
========================================================================
