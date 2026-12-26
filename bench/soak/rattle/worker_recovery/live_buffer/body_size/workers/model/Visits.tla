---------------------------- MODULE Visits ----------------------------
EXTENDS Naturals, FiniteSets
CONSTANT Miscount
VARIABLES steady, probe, owner, stage, uploads, echoes, probes, used, prior
workers == 1..4
fixed == <<steady, probe>>
vars == <<fixed, owner, stage, uploads, echoes, probes, used, prior>>
Heads == [i \in workers |-> uploads[i] + echoes[i] + probes[i]]
Seen(v) == {i \in workers : v[i] > 0}
Total(v) == v[1] + v[2] + v[3] + v[4]

\* First quiet sample. Steady 1, probe 2, both upload sockets served
\* by 3, quiet query on 1. All sockets then close. Counters persist.
oldUploads == <<0,0,2,0>>
oldEchoes == <<2,0,2,0>>
Init == /\ uploads = oldUploads /\ echoes = oldEchoes /\ probes = <<1,2,0,0>>
        /\ used = {3} /\ prior = {} /\ owner = 0 /\ stage = "open"
        /\ steady \in workers /\ probe \in workers /\ steady # probe

\* The second period fixes two sockets and rotates one upload per wave.
Wave == /\ stage = "open" /\ owner' \in workers \ {steady, probe}
        /\ uploads' = [uploads EXCEPT ![owner'] = @ + 1]
        /\ used' = used \cup {owner'}
        /\ echoes' = [echoes EXCEPT ![steady] = @ + 1]
        /\ probes' = [probes EXCEPT ![probe] = @ + 1]
        /\ stage' = "marker" /\ UNCHANGED <<fixed, prior>>

\* Change only the accounting in the control. Head totals still match.
Marker == /\ stage = "marker"
          /\ \E i \in IF Miscount /\ Total(uploads) = 4 THEN workers \ {owner} ELSE {owner} :
                echoes' = [echoes EXCEPT ![i] = @ + 1]
          /\ owner' = 0 /\ stage' = IF Total(uploads) = 4 THEN "quiet" ELSE "open"
          /\ UNCHANGED <<fixed, uploads, probes, used, prior>>

Settle == /\ stage = "quiet" /\ prior' = Seen(Heads)
          /\ \E i \in workers : probes' = [probes EXCEPT ![i] = @ + 1]
          /\ stage' = "done" /\ UNCHANGED <<fixed, owner, uploads, echoes, used>>

Done == stage = "done"
Step == Wave \/ Marker \/ Settle
Next == Step \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Step)
Progress == <>Done

Totals == Done => <<Total(uploads), Total(echoes), Total(probes)>> = <<4,8,6>>
Owners == /\ Seen(uploads) = used /\ used \subseteq Seen(Heads)
          /\ (Done => {1,2,3} \subseteq prior /\ prior \subseteq Seen(Heads))
Pairs == Done => \A i \in workers :
    LET u == uploads[i] - oldUploads[i]
        e == echoes[i] - oldEchoes[i]
    IN /\ (u <= 2 /\ e = u) \/ (u = 0 /\ e = 2)
       /\ (e > u) = (i = steady)

\* Require examples at the same head totals, including a per-index tie.
NoRepeat == ~(Done /\ Seen(Heads) = {1,2,3} /\ used = {3})
NoQuietOnly == ~(Done /\ prior = {1,2,3} /\ Seen(Heads) = workers /\ used = {3})
NoTwo == ~(Done /\ Heads = <<6,4,6,2>> /\ Cardinality(used) = 2)
NoThree == ~(Done /\ Heads = <<6,4,6,2>> /\ Cardinality(used) = 3)
=======================================================================
