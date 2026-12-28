--------------------------- MODULE ReplySpare ---------------------------
EXTENDS Naturals
CONSTANT Mode
VARIABLES phase, worker, parked, bytes, used, sent, ack
vars == <<phase, worker, parked, bytes, used, sent, ack>>

\* Two different connections, one worker. The first writes a prefix
\* before parking. The second can run before or after the first resumes.
Init == /\ phase = "sending" /\ worker = 1 /\ parked = 0
        /\ bytes = <<1,0>> /\ used = 1 /\ sent = 3 /\ ack = 0
Park == /\ phase = "sending"
        /\ parked' = worker /\ worker' = IF Mode = "alias" THEN worker ELSE 2
        /\ phase' = "return" /\ used' = IF Mode = "dirty" THEN 1 ELSE 0
        /\ UNCHANGED <<bytes, sent, ack>>
Other == /\ phase = "return"
         /\ bytes' = [bytes EXCEPT ![worker] = 2]
         /\ phase' = "other" /\ used' = 1
         /\ UNCHANGED <<worker, parked, sent, ack>>
Resume == /\ parked # 0
          /\ ack' = bytes[parked]
          /\ sent' = IF Mode = "restart" THEN 0 ELSE sent
          /\ parked' = 0
          /\ UNCHANGED <<phase, worker, bytes, used>>
Next == Park \/ Resume \/ Other \/ (phase = "other" /\ parked = 0 /\ UNCHANGED vars)
Goal == /\ (phase # "return" \/ used = 0)
        /\ ack \in {0,1} /\ sent = 3
============================================================================
