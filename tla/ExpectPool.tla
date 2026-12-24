-------------------------- MODULE ExpectPool --------------------------
EXTENDS Naturals
CONSTANTS Size, Fault
VARIABLES received, forwarded, consumed, final, closeFront, closeBack, front, back
vars == <<received, forwarded, consumed, final, closeFront, closeBack, front, back>>
Init == /\ received = 0 /\ forwarded = 0 /\ consumed = 0
        /\ final = FALSE /\ closeFront \in BOOLEAN /\ closeBack \in BOOLEAN
        /\ front = "busy" /\ back = "busy"
Move == /\ ~final
        /\ UNCHANGED <<final,closeFront,closeBack,front,back>>
        /\ \/ /\ received < Size /\ received' = received+1
              /\ UNCHANGED <<forwarded,consumed>>
           \/ /\ forwarded < received /\ forwarded' = forwarded+1
              /\ UNCHANGED <<received,consumed>>
           \/ /\ consumed < forwarded /\ consumed' = consumed+1
              /\ UNCHANGED <<received,forwarded>>
Reply == /\ ~final /\ final' = TRUE
         /\ UNCHANGED <<received,forwarded,consumed,closeFront,closeBack,front,back>>
Decision(count,close,link) ==
    IF (count = Size \/ Fault = link) /\ (~close \/ Fault = "ignore")
    THEN "reuse" ELSE "closed"
Finish == /\ final
          /\ UNCHANGED <<received,forwarded,consumed,final,closeFront,closeBack>>
          /\ \/ /\ front = "busy" /\ UNCHANGED back
                /\ front' = Decision(received,closeFront,"front")
             \/ /\ back = "busy" /\ UNCHANGED front
                /\ back' = Decision(IF Fault = "back" THEN received ELSE IF Fault = "sent" THEN forwarded ELSE consumed,closeBack,"unused")
Done == front # "busy" /\ back # "busy"
Step == Move \/ Reply \/ Finish
Next == Step \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Step)
Progress == <>Done
Ordered == consumed <= forwarded /\ forwarded <= received /\ received <= Size
FrontBoundary == front = "reuse" => (final /\ received = Size)
BackBoundary == back = "reuse" => (final /\ consumed = Size)
HonorClose == (closeFront => front # "reuse") /\ (closeBack => back # "reuse")
=======================================================================
