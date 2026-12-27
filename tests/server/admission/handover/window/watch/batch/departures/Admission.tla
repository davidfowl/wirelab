------------------------ MODULE Admission ------------------------
EXTENDS Naturals

CONSTANTS Slots, Limit, Fault
VARIABLES sent, departed, retired, admitted, scan, invalid
vars == <<sent, departed, retired, admitted, scan, invalid>>

Batch == Fault \in {"batch", "batchFixed"}
Full == admitted = retired + departed
Waiting == sent > admitted
Eligible == Full /\ Waiting /\ retired + departed < Slots

Init == /\ sent = 0 /\ departed = 0 /\ retired = 0 /\ admitted = 0
        /\ scan = FALSE /\ invalid = FALSE

New == /\ sent < Limit
       /\ sent' = sent + 1
       /\ UNCHANGED <<departed, retired, admitted, scan, invalid>>
Leave == /\ departed + retired < Slots /\ Fault # "batchFixed"
         /\ departed' = departed + 1
         /\ UNCHANGED <<sent, retired, admitted, scan, invalid>>
Notice == /\ Eligible /\ ~scan
          /\ scan' = TRUE
          /\ UNCHANGED <<sent, retired, admitted, departed, invalid>>
GiveUp == /\ scan /\ retired + departed < Slots
          /\ (Full \/ Fault = "stale")
          /\ (Waiting \/ Batch)
          /\ invalid' = (invalid \/ ~Eligible)
          /\ retired' = retired + 1
          /\ scan' = Batch
          /\ UNCHANGED <<sent, departed, admitted>>
Accept == /\ ~Full /\ Waiting
          /\ admitted' = admitted + 1
          /\ UNCHANGED <<sent, departed, retired, scan, invalid>>
Next == New \/ Leave \/ Notice \/ GiveUp \/ Accept
        \/ (sent = Limit /\ ~Waiting /\ UNCHANGED vars)

Spec == Init /\ [][Next]_vars
        /\ WF_vars(Notice) /\ WF_vars(GiveUp) /\ WF_vars(Accept)
Safe == ~invalid /\ admitted <= sent /\ retired <= admitted + 1
        /\ retired <= sent /\ admitted <= retired + departed
Progress == Waiting ~> ~Waiting
================================================================
