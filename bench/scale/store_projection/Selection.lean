-- Initial fields after parsing and normalization. A field can have the
-- target name, the control name, or another name. Only literal "*" matches.
inductive Name where
  | target | neighbor | other
  deriving BEq

structure Field where
  name : Name
  star : Bool

def isMatch (f : Field) := f.name == .target && f.star
def selected (n : Name) (fs : List Field) := fs.filter (fun f => f.name == n)

theorem preserve (fs : List Field) :
    (selected .target fs).any isMatch = fs.any isMatch := by
  induction fs with
  | nil => rfl
  | cons f fs ih =>
    obtain ⟨n, s⟩ := f
    unfold selected at *
    cases n <;> cases s <;> first | exact ih | rfl

theorem discarded (fs : List Field) :
    (selected .neighbor fs).any isMatch = false := by
  induction fs with
  | nil => rfl
  | cons f fs ih =>
    obtain ⟨n, s⟩ := f
    unfold selected at *
    cases n <;> cases s <;> first | exact ih | rfl

-- Decoded counterparts of control.CASES, with Host common to all.
def casesOnWire : List (List Field) :=
  [[], [⟨.target, true⟩], [⟨.target, true⟩], [⟨.target, false⟩],
   [⟨.neighbor, true⟩], List.replicate 49 ⟨.other, false⟩,
   List.replicate 49 ⟨.other, false⟩ ++ [⟨.target, true⟩]]

def main : IO Unit := do
  for (label, keep) in [("stock", id), ("project", selected .target),
                         ("neighbor", selected .neighbor)] do
    for verb in ["GET", "HEAD"] do
      let codes := casesOnWire.map fun fields =>
        if (keep (⟨.other, false⟩ :: fields)).any isMatch then "304" else "200"
      IO.println (String.intercalate " " (label :: verb :: codes ++ ["404", "404"]))
