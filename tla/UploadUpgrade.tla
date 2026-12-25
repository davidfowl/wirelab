-------------------------- MODULE UploadUpgrade --------------------------
EXTENDS Naturals
CONSTANT Fault
VARIABLES last, eager, sent, forwarded, consumed, written, flushed, relayed, seen, owner
upload == <<sent, forwarded, consumed>>
reply == <<written, flushed, relayed, seen>>
vars == <<last, eager, upload, reply, owner>>

\* Start after accepting one POST head with Expect and a matching offer.
\* Two content units, then for chunks a zero chunk, trailer and blank line.
\* The unit after last is opaque. Replies 1 and 2 stand for 100 and 101.
Init == /\ last \in {2, 5} /\ eager \in BOOLEAN
        /\ sent = 0 /\ forwarded = 0 /\ consumed = 0
        /\ written = 0 /\ flushed = 0 /\ relayed = 0 /\ seen = 0
        /\ owner = FALSE

Client == /\ IF sent < last THEN eager \/ seen >= 1 ELSE sent = last /\ seen = 2
          /\ sent' = sent + 1
          /\ UNCHANGED <<forwarded, consumed, reply, owner>>
Forward == /\ forwarded < sent /\ forwarded' = forwarded + 1
           /\ UNCHANGED <<sent, consumed, reply, owner>>
Read == /\ consumed < forwarded
        /\ IF owner THEN TRUE ELSE written = 1 /\ flushed = 1 /\ consumed < last
        /\ consumed' = consumed + 1
        /\ UNCHANGED <<sent, forwarded, reply, owner>>

Write == /\ written = 0 \/ (written = 1 /\
            (consumed = last \/ (Fault = "boundary" /\ consumed + 1 = last)))
         /\ written' = written + 1
         /\ UNCHANGED <<upload, flushed, relayed, seen, owner>>
Flush == /\ flushed < written /\ ~(Fault = "grant" /\ written = 1)
         /\ flushed' = flushed + 1
         /\ UNCHANGED <<upload, written, relayed, seen, owner>>
Relay == /\ relayed < flushed /\ relayed' = relayed + 1
         /\ UNCHANGED <<upload, written, flushed, seen, owner>>
Observe == /\ seen < relayed /\ seen' = seen + 1
           /\ UNCHANGED <<upload, written, flushed, relayed, owner>>
Publish == /\ ~owner /\ written = 2 /\ (flushed = 2 \/ Fault = "owner")
           /\ owner' = TRUE /\ UNCHANGED <<upload, reply>>

Done == consumed = last + 1
Work == /\ UNCHANGED <<last, eager>>
        /\ Client \/ Forward \/ Read \/ Write \/ Flush \/ Relay \/ Observe \/ Publish
Next == Work \/ (Done /\ UNCHANGED vars)
\* Every non-stuttering step increases one bounded counter or publishes once.
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)
Order == consumed <= forwarded /\ forwarded <= sent /\ sent <= last + 1
         /\ seen <= relayed /\ relayed <= flushed /\ flushed <= written
Boundary == written = 2 => consumed >= last
Publication == owner => flushed = 2
Opaque == consumed > last => owner /\ seen = 2
Progress == <>Done
=============================================================================
