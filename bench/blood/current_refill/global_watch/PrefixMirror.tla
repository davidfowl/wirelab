---------------------------- MODULE PrefixMirror ----------------------------
EXTENDS Naturals
CONSTANT Mode
VARIABLES phase, generation, guest, mirror, epoch, wrote, previous, pick
vars == <<phase, generation, guest, mirror, epoch, wrote, previous, pick>>

\* One serialized seat, two accepted lifetimes and a rival room with
\* one eligible stamp 2. The local idle stamp is 1 then 3. All
\* nonempty heads are "prefix". Empty heads in closing/upload state
\* are "blocked". We model directory visibility, not the HTTP parser.
Never == 4
Idle == IF generation = 1 THEN 1 ELSE 3
Kinds == {"idle", "prefix", "blocked"}
Init == /\ phase = "vacant" /\ generation = 0 /\ epoch = 0
        /\ guest = "none" /\ previous = "none" /\ mirror = 0
        /\ wrote = FALSE /\ pick = "unread"

\* filled_slot advances history before the incoming seat is visible.
\* The old zero remains until sit. Real fresh guests have no prefix.
Accept ==
    /\ phase = "vacant" /\ generation < 2
    /\ generation' = generation + 1 /\ phase' = "incoming"
    /\ epoch' = epoch + 1 /\ pick' = "unread"
    /\ UNCHANGED <<mirror, guest, previous, wrote>>

\* Sit and Stand linearize at the directory store (or its omission)
\* inside the local table lock. A held guest can change either way.
Sit(kind) ==
    LET fresh == phase = "incoming"
        publish == (kind # "prefix" \/ Mode = "redundant") /\
                   ~(Mode = "reuse" /\ fresh /\ generation = 2) /\
                   ~(Mode = "sticky" /\ guest = "prefix" /\ kind = "idle")
        stamp == IF kind = "idle" \/ Mode = "busyIdle" THEN Idle ELSE Never
    IN /\ (phase = "working" \/ fresh)
       /\ ~fresh \/ kind = "idle" \/ (Mode = "firstHead" /\ kind = "prefix")
       /\ phase' = "seated" /\ guest' = kind
       /\ previous' = IF fresh /\ previous = "prefix" THEN "oldPrefix" ELSE guest
       /\ wrote' = publish /\ mirror' = IF publish THEN stamp ELSE mirror
       /\ pick' = "unread" /\ UNCHANGED <<generation, epoch>>

Stand ==
    /\ phase = "seated" /\ phase' = "working"
    /\ wrote' = (guest # "prefix" /\ Mode # "skipStand")
    /\ mirror' = IF wrote' THEN Never ELSE mirror
    /\ pick' = "unread" /\ UNCHANGED <<guest, previous, generation, epoch>>

\* Vacate publishes zero before bumping history. Even a rejected
\* incoming watch can vacate. No reuse before that bump.
Vacate ==
    /\ phase \in {"incoming", "working"} /\ phase' = "zero"
    /\ mirror' = IF Mode = "skipZero" THEN mirror ELSE 0
    /\ guest' = "none" /\ previous' = guest /\ pick' = "unread"
    /\ UNCHANGED <<generation, epoch, wrote>>
Bump ==
    /\ phase = "zero" /\ phase' = "vacant"
    /\ epoch' = IF Mode = "skipEpoch" THEN epoch ELSE epoch + 1
    /\ pick' = "unread" /\ UNCHANGED <<generation, guest, mirror, previous, wrote>>

\* One rival snapshot may interleave at every boundary. It is valid
\* only at the observation, never an authorization to retire later.
Choose(stamp) == IF stamp = 0 THEN "vacancy" ELSE IF stamp < 2 THEN "local" ELSE "rival"
Inspect ==
    /\ pick = "unread" /\ pick' = Choose(mirror)
    /\ UNCHANGED <<phase, generation, guest, mirror, epoch, wrote, previous>>
Next == Accept \/ (\E k \in Kinds: Sit(k)) \/ Stand \/ Vacate \/ Bump
        \/ Inspect \/ UNCHANGED vars

\* Reference is the original unconditional publication policy.
Reference == CASE phase = "working" -> Never
               [] phase = "seated" -> IF guest = "idle" THEN Idle ELSE Never
               [] OTHER -> 0
Goal ==
    /\ (pick # "unread" => mirror = Reference /\ pick = Choose(Reference))
    /\ epoch + (IF phase = "vacant" THEN 0 ELSE 1) = 2 * generation
    /\ (phase \in {"working", "seated"} /\ pick # "unread" => wrote = (guest # "prefix"))
    \* Witnesses for changing head state and the gap before history.
    /\ (Mode = "filled" => ~(phase = "seated" /\ guest = "prefix" /\ previous = "idle" /\ pick = "rival"))
    /\ (Mode = "cleared" => ~(phase = "seated" /\ guest = "idle" /\ previous = "prefix" /\ pick = "local"))
    /\ (Mode = "gap" => ~(phase = "zero" /\ pick = "vacancy" /\ epoch = 1))
    /\ (Mode = "second" => ~(phase = "seated" /\ previous = "oldPrefix" /\ mirror = 3 /\ pick = "rival"))
===========================================================================
