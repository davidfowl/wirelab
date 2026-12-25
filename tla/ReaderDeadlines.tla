------------------------- MODULE ReaderDeadlines -------------------------
EXTENDS Naturals
CONSTANT Fault
VARIABLES progressAt, secondAt, thirdAt, now, progressed, bodyEnd, graceEnd,
          completed, failed, replied, host
plan == <<progressAt, secondAt, thirdAt>>
vars == <<plan, now, progressed, bodyEnd, graceEnd, completed, failed, replied, host>>

\* One tick stands for 300 ms. Reader 1 enters at zero. Readers 2 and 3
\* enter at tick 4 immediately before the host stops admission.
Readers == 1..3
Body == 8
StopAt == 4
Grace == 6
Start(i) == IF i = 1 THEN 0 ELSE StopAt
Pending == Readers \ (completed \cup failed)

\* Reader 1 makes progress without supplying its last byte. Reader 2
\* finishes. Reader 3 either finishes or withholds its last byte (0).
Init == /\ progressAt \in {2, 4, 6}
        /\ \/ secondAt \in (StopAt + 1)..(Body - 1) /\ thirdAt = Body + 1
           \/ secondAt = Body + 1 /\ thirdAt = 0
        /\ now = 0 /\ progressed = FALSE /\ host = "open"
        /\ bodyEnd = [i \in Readers |-> Start(i) + Body] /\ graceEnd = 0
        /\ completed = {} /\ failed = {} /\ replied = {}

Partial == /\ now = progressAt /\ ~progressed /\ progressed' = TRUE
           /\ bodyEnd' = IF Fault = "renew" THEN [bodyEnd EXCEPT ![1] = now + Body] ELSE bodyEnd
           /\ UNCHANGED <<plan,now,graceEnd,completed,failed,replied,host>>
Stop == /\ now = StopAt /\ host = "open"
        /\ host' = "draining" /\ graceEnd' = now + Grace
        /\ UNCHANGED <<plan,now,progressed,bodyEnd,completed,failed,replied>>

Expired(i) == now >= bodyEnd[i] \/ now >= graceEnd
Ready(i) == (i = 2 /\ now = secondAt) \/ (i = 3 /\ now = thirdAt)
Finish(i) == /\ i \in Pending /\ Ready(i) /\ ~Expired(i)
             /\ completed' = completed \cup {i} /\ replied' = replied \cup {i}
             /\ graceEnd' = IF Fault = "extend" THEN now + Grace ELSE graceEnd
             /\ UNCHANGED <<plan,now,progressed,bodyEnd,failed,host>>

\* A failed read can still be followed by a handler trying to send 200.
Expire(i) == /\ i \in Pending /\ Expired(i)
             /\ LET victims == IF Fault = "cascade" /\ i = 1 THEN Pending ELSE {i}
                IN /\ failed' = failed \cup victims
                   /\ replied' = IF Fault = "publish" THEN replied \cup victims ELSE replied
             /\ UNCHANGED <<plan,now,progressed,bodyEnd,graceEnd,completed,host>>
Report == /\ Pending = {}
          /\ host' = IF now >= graceEnd \/ (Fault = "blame" /\ failed # {})
                     THEN "TimedOut" ELSE "Drained"
          /\ UNCHANGED <<plan,now,progressed,bodyEnd,graceEnd,completed,failed,replied>>

\* Handle all events due in a tick in either order before time advances.
Tick == /\ progressed \/ now # progressAt
        /\ IF host = "open" THEN now < StopAt
              ELSE host = "draining" /\ Pending # {} /\ (\A i \in Pending : ~Ready(i) /\ ~Expired(i))
        /\ now' = now + 1
        /\ UNCHANGED <<plan,progressed,bodyEnd,graceEnd,completed,failed,replied,host>>

Done == host \in {"TimedOut", "Drained"}
Work == Tick \/ Partial \/ Stop
        \/ (host = "draining" /\ (Report \/ (\E i \in Readers : Finish(i) \/ Expire(i))))
Next == Work \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)

\* Compare observations with the original admission and stop times,
\* independently of any later writes to the implementation's timers.
Independent == /\ \A i \in failed : now >= Start(i) + Body \/ now >= StopAt + Grace
               /\ Done => completed = (IF thirdAt = 0 THEN {2} ELSE {2, 3})
OriginalBudget == \A i \in Pending : now <= Start(i) + Body
OneGrace == now <= StopAt + Grace
Publication == replied = completed
Accounting == Done => /\ Pending = {} /\ completed \cap failed = {}
                      /\ (host = "TimedOut") = (now >= StopAt + Grace)
Progress == <>Done
=========================================================================
