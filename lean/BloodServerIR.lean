namespace BloodServerIR

-- The extractor admits only private Boolean byte slots, isolated SSA
-- temporaries and whole blocks with one explicit terminator. Uninitialized
-- loads, unexpected labels and exhaustion of the step bound fail closed.
inductive Block where
  | jump (pc : Nat)
  | branch (slot yes no : Nat)
  | store (slot : Nat) (value : Bool) (next : Nat)
  | read (slot : Nat)
  | answer (value : Bool)

abbrev Graph := Nat → Option Block
abbrev Slots := Nat → Option Bool

def run (code : Graph) : Nat → Nat → Slots → Option Bool
  | 0, _, _ => none
  | fuel + 1, pc, locals => do
    match ← code pc with
    | .jump dest => run code fuel dest locals
    | .branch i yes no => run code fuel (if ← locals i then yes else no) locals
    | .store i v dest => run code fuel dest (fun j => if j == i then some v else locals j)
    | .read i => locals i
    | .answer v => some v

def execute (code : Graph) (t g c e p a n o : Bool) : Option Bool :=
  run code 64 0 (fun i => [t, g, c, e, p, a, n, o][i]?)

end BloodServerIR
