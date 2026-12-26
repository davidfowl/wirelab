---------------------------- MODULE ReaderWait ----------------------------
CONSTANT Mode
VARIABLE done
Init == done = {}
Event(name, needs) ==
    /\ name \notin done /\ needs \subseteq done
    /\ done' = done \cup {name}

\* All GETs queued. Entry does not imply the reader has slept.
Reader == \/ Event("gets", {})
          \/ Event("mark", IF Mode = "ordinary" THEN {"armed"} ELSE {"gets"})
          \/ Event("recv", {"mark"})
          \/ ("bytes" \notin done /\ Event("sleep", {"recv"}))
          \/ Event("reply", {"recv", "bytes"})

\* The helper sees S after the Python marker. Only the unrelated
\* control permits an observation before actual socket entry.
Needs == CASE Mode = "ordinary" -> {"gets"}
           [] Mode = "waiting" -> {"seen"}
           [] Mode = "unrelated" -> {"seen"}
           [] Mode = "early" -> {"mark"}
           [] Mode = "cycle" -> {"seen", "write"}
Gate == \/ (Mode # "ordinary" /\ "bytes" \notin done /\
            Event("seen", IF Mode = "unrelated" THEN {"mark"} ELSE {"sleep"}))
        \/ Event("armed", Needs)

\* The entire reply becoming readable and stamping the continuation
\* both follow write start. Neither is required before the other.
Server == \/ Event("launch", {"armed"})
          \/ Event("accept", {"launch"})
          \/ Event("write", {"accept"})
          \/ Event("bytes", {"write"})
          \/ Event("written", {"write"})

Step == Reader \/ Gate \/ Server
Done == {"reply", "written"} \subseteq done
Next == Step \/ (Done /\ UNCHANGED done)
Spec == Init /\ [][Next]_done /\ WF_done(Step)
Progress == <>Done

Ordered == /\ ("armed" \in done => "gets" \in done)
           /\ ("write" \in done => {"armed", "launch", "accept"} \subseteq done)
           /\ ("reply" \in done => {"write", "recv", "bytes"} \subseteq done)
Ready == (Mode # "ordinary" /\ "armed" \in done) => {"recv", "sleep", "seen"} \subseteq done

\* False claims. Ask for both observable orders even with a sleeping reader.
ReaderFirst == "written" \in done => "mark" \in done
WrittenFirst == "reply" \in done => "written" \in done
ReplyFirst == {"written", "bytes", "sleep"} \subseteq done => "reply" \in done
============================================================================
