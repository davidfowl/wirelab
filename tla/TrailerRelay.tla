-------------------------- MODULE TrailerRelay --------------------------
EXTENDS Naturals, Sequences
CONSTANT Fault
\* One GET and one queued GET. Model only the two X-Note occurrences.
\* Each relay action consumes one origin event. The relay can omit a
\* dispensable trailer but must still forward the final empty line.
Events == <<"head", "body", "zero", "trailer", "cr", "lf", "next">>
VARIABLES keep, sent, closed, forwarded, wire, eof, read, pending, initial, tails, published, done
vars == <<keep, sent, closed, forwarded, wire, eof, read, pending, initial, tails, published, done>>
Init == /\ keep \in BOOLEAN /\ sent = 0 /\ closed = FALSE
        /\ forwarded = 0 /\ wire = <<>> /\ eof = FALSE /\ read = 0
        /\ pending = [h |-> <<>>, t |-> <<>>] /\ initial = <<>> /\ tails = <<>> /\ published = FALSE
        /\ done = "pending"
Send == /\ ~closed /\ sent < Len(Events) /\ sent' = sent + 1
        /\ UNCHANGED <<keep, closed, forwarded, wire, eof, read, pending, initial, tails, published, done>>
Cut == /\ ~closed /\ sent \in 1..5 /\ closed' = TRUE
       /\ UNCHANGED <<keep, sent, forwarded, wire, eof, read, pending, initial, tails, published, done>>
Relay == /\ forwarded < sent
         /\ LET e == Events[forwarded + 1] IN
            /\ ~(Fault = "stall" /\ e = "lf" /\ ~keep)
            /\ wire' = IF e = "trailer" /\ ~keep THEN wire ELSE Append(wire, e)
         /\ forwarded' = forwarded + 1
         /\ UNCHANGED <<keep, sent, closed, eof, read, pending, initial, tails, published, done>>
End == /\ closed /\ forwarded = sent /\ ~eof /\ eof' = TRUE
       /\ UNCHANGED <<keep, sent, closed, forwarded, wire, read, pending, initial, tails, published, done>>
Read == /\ read < Len(wire) /\ wire[read+1] # "next"
        /\ read' = read + 1
        /\ pending' = CASE wire[read+1] = "head" -> [pending EXCEPT !.h = <<"start">>]
                         [] wire[read+1] = "trailer" -> [pending EXCEPT !.t = <<"end">>]
                         [] OTHER -> pending
        /\ UNCHANGED <<keep, sent, closed, forwarded, wire, eof, initial, tails, published, done>>
Complete == read > 0 /\ wire[read] = "lf"
Publish == /\ done = "pending" /\ ~published
           /\ Complete \/ (Fault = "early" /\ read > 0 /\ wire[read] = "zero")
           /\ initial' = IF Fault = "merge" THEN pending.h \o pending.t ELSE pending.h
           /\ tails' = IF Fault = "merge" THEN <<>> ELSE pending.t
           /\ published' = TRUE
           /\ UNCHANGED <<keep, sent, closed, forwarded, wire, eof, read, pending, done>>
Reject == /\ eof /\ read = Len(wire) /\ done = "pending" /\ done' = "rejected"
          /\ UNCHANGED <<keep, sent, closed, forwarded, wire, eof, read, pending, initial, tails, published>>
NextReply == /\ published /\ Complete /\ read < Len(wire) /\ wire[read+1] = "next"
             /\ done = "pending" /\ done' = "success"
             /\ UNCHANGED <<keep, sent, closed, forwarded, wire, eof, read, pending, initial, tails, published>>
Finished == done # "pending"
Work == Send \/ Cut \/ Relay \/ End \/ Read \/ Publish \/ Reject \/ NextReply
Next == Work \/ (Finished /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)
Expected == IF keep THEN <<"end">> ELSE <<>>
Ordered == read <= Len(wire) /\ Len(wire) <= forwarded /\ forwarded <= sent /\ sent <= Len(Events)
Outcome == /\ (done = "success" => published /\ Complete /\ ~closed)
           /\ (done = "rejected" => eof /\ sent < 6)
BeforePublish == published => Complete
AllValues == published => initial \o tails = <<"start">> \o Expected
Separate == published => initial = <<"start">> /\ tails = Expected
Completion == <>Finished
=============================================================================
