------------------------------- MODULE Lead -------------------------------
EXTENDS Naturals
CONSTANT Policy

VARIABLES now, mark, cutoff, owner, drain, phase, seen, polls, bypass
vars == <<now, mark, cutoff, owner, drain, phase, seen, polls, bypass>>

\* Time in ms from the first ordinary pop. One queued peer remains
\* throughout. The first poll saw it. The second report comes later.
Init ==
    /\ now \in {5,35} /\ mark \in {60,100} /\ cutoff = 0
    /\ owner = "absent" /\ drain = 0 /\ phase = "join"
    /\ seen = FALSE /\ polls = 1 /\ bypass = FALSE

Done == phase = "released"
Off == owner \in {"absent","claimed"}
Pending == Off /\ now < mark
Visible == now < drain

\* A claim can precede a closing seat. The worker can also return
\* normally. Publication can interleave with either pair of reads.
Worker ==
    /\ ~Done /\ now >= 35 /\ Off
    /\ IF owner = "absent"
       THEN /\ owner' \in {"claimed","ordinary"} /\ UNCHANGED drain
       ELSE /\ owner' = "closing" /\ drain' = now + 100
    /\ UNCHANGED <<now,mark,cutoff,phase,seen,polls,bypass>>

\* The two old orders read the claim before testing the marked seat
\* on join, or read the entire drain before testing it on grant.
Read ==
    /\ phase \in {"join","grant"}
    /\ polls' = IF phase = "join" THEN polls + 1 ELSE polls
    /\ seen' = CASE Policy = "old" /\ phase = "join" -> FALSE
                  [] Policy = "stale" /\ phase = "join" -> owner \in {"claimed","closing"}
                  [] Policy = "invert" /\ phase = "grant" -> Visible
                  [] OTHER -> Pending
    /\ phase' = IF phase = "join" THEN "joining" ELSE "granting"
    /\ UNCHANGED <<now,mark,cutoff,owner,drain,bypass>>

Decide ==
    /\ phase \in {"joining","granting"}
    /\ LET joining == phase = "joining"
           block == CASE Policy = "stale" /\ joining -> Pending \/ (seen /\ Visible)
                      [] Policy = "invert" /\ ~joining -> Pending \/ seen
                      [] OTHER -> seen \/ Visible
           hold == block /\ (joining \/ (~bypass /\ now < cutoff))
       IN /\ phase' = IF hold THEN (IF joining THEN "grant" ELSE "wait") ELSE "released"
          /\ cutoff' = IF hold /\ joining THEN now + 750 ELSE cutoff
    /\ UNCHANGED <<now,mark,owner,drain,seen,polls,bypass>>

\* Representative revisits. Collapse repeated unchanged observations.
Wake ==
    /\ phase = "wait" /\ phase' = "grant"
    /\ now' = CASE now < 35 -> 35
                 [] Pending -> mark
                 [] Visible /\ drain < cutoff -> drain
                 [] OTHER -> cutoff
    /\ UNCHANGED <<mark,cutoff,owner,drain,seen,polls,bypass>>

Override ==
    /\ phase = "grant" /\ ~bypass /\ bypass' = TRUE
    /\ UNCHANGED <<now,mark,cutoff,owner,drain,phase,seen,polls>>

Step == Worker \/ Read \/ Decide \/ Wake \/ Override
Spec == Init /\ [][Step \/ (Done /\ UNCHANGED vars)]_vars /\ WF_vars(Step)
Complete == <>Done
Protected == Done /\ ~bypass /\ now < mark => ~Off /\ ~Visible
NoExpiry == ~(Done /\ ~bypass /\ now = 100 /\ mark = 100 /\ Off)
NoClip == ~(Done /\ ~bypass /\ now = 60 /\ mark = 60 /\ Off)
NoDrain == ~(Done /\ ~bypass /\ now = 135 /\ drain = 135)
\* Incorrect inference from two readiness observations and one actual waiter.
Counted == polls <= 1
============================================================================
