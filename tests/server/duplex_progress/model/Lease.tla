---------------------------- MODULE Lease ----------------------------
CONSTANT Mode
VARIABLES eof, signalled, held, rejected, reading
vars == <<eof, signalled, held, rejected, reading>>

\* A response write already owns the payload. The peer ends its incomplete
\* upload and waits for the server outcome before draining the response.
Init == /\ eof = FALSE /\ signalled = FALSE /\ held = TRUE
        /\ rejected = FALSE /\ reading = FALSE
EndUpload == /\ ~eof /\ eof' = TRUE
             /\ UNCHANGED <<signalled, held, rejected, reading>>
Signal == /\ eof /\ ~signalled /\ Mode # "noCancel" /\ signalled' = TRUE
          /\ UNCHANGED <<eof, held, rejected, reading>>
\* The transport can complete late, even successfully. Only completion
\* returns the buffer. A stuck transport needs the peer to resume reading.
Release == /\ held /\ (reading \/ (signalled /\ Mode # "stuck"))
           /\ held' = FALSE /\ UNCHANGED <<eof, signalled, rejected, reading>>
Publish == /\ eof /\ ~rejected /\ (~held \/ (Mode = "early" /\ signalled))
           /\ rejected' = TRUE /\ UNCHANGED <<eof, signalled, held, reading>>
Read == /\ rejected /\ ~reading /\ reading' = TRUE
        /\ UNCHANGED <<eof, signalled, held, rejected>>

Done == reading /\ ~held
Work == EndUpload \/ Signal \/ Publish \/ Read
Next == Work \/ Release \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work) /\ WF_vars(Release)
Ownership == rejected => ~held
Progress == <>Done
======================================================================
