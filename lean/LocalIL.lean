namespace LocalIL

-- ECMA-335 III.3.38, III.3.43, III.3.44 and III.3.63. The first four slots
-- have one-byte opcodes. Later ones use the short form with one operand.
-- The extractors refuse a slot above 255. Argument 0 is the receiver.
def ldarg (n : Nat) : List Nat := if n < 4 then [2+n] else [0x0e,n]
def ldloc (n : Nat) : List Nat := if n < 4 then [6+n] else [0x11,n]
def stloc (n : Nat) : List Nat := if n < 4 then [10+n] else [0x13,n]
def ldloca (n : Nat) : List Nat := [0x12,n]

-- A load decodes to only one slot, so a block that stores one slot
-- and reloads another cannot match a pattern that names the same slot.
theorem ldlocInjective {m n : Nat} (h : ldloc m = ldloc n) : m = n := by
  unfold ldloc at h
  split at h <;> split at h <;> simp_all <;> omega

theorem stlocInjective {m n : Nat} (h : stloc m = stloc n) : m = n := by
  unfold stloc at h
  split at h <;> split at h <;> simp_all <;> omega

#print axioms ldlocInjective
#print axioms stlocInjective
end LocalIL
