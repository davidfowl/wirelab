------------------------------- MODULE Retry -------------------------------
EXTENDS IdlePool
CONSTANT Again
VARIABLE spent
allVars == <<phase, free, job, stopping, delayed, spent>>

\* Count successful claims since the worker last finished a guest.
\* A fresh reply displaces any pending follow-up. Skip enters deferred.
Start == Init /\ spent = [w \in Workers |-> 0]
Claim(w) == Timeout(w) /\ spent' = [spent EXCEPT ![w] = @ + 1]
Finish(w) ==
    /\ phase[w] = "trimming"
    /\ phase' = [phase EXCEPT ![w] =
         IF Again /\ spent[w] = 1 THEN "armed" ELSE "parked"]
    /\ free' = free + 1
    /\ UNCHANGED <<job, stopping, delayed, spent>>
Respond(w) == Reply(w) /\ spent' = [spent EXCEPT ![w] = 0]

Advance == ((Arrive \/ Stop) /\ UNCHANGED spent)
           \/ (Done /\ UNCHANGED allVars)
           \/ (\E w \in Workers :
                  Claim(w) \/ Finish(w) \/ Respond(w)
                  \/ ((Skip(w) \/ Take(w) \/ Exit(w)) /\ UNCHANGED spent))

\* Same fairness as IdlePool. A timeout need never happen.
Run == /\ Start /\ [][Advance]_allVars /\ WF_allVars(Arrive /\ UNCHANGED spent) /\ WF_allVars(Stop /\ UNCHANGED spent)
       /\ \A w \in Workers :
            /\ WF_allVars(Finish(w)) /\ WF_allVars(Take(w) /\ UNCHANGED spent)
            /\ WF_allVars(Respond(w)) /\ WF_allVars(Exit(w) /\ UNCHANGED spent)

Once == \A w \in Workers : spent[w] <= 1
Twice == \A w \in Workers : spent[w] <= 2
============================================================================
