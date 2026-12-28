-- From repo root, with d a temporary directory:
-- g=bench/deployment/footprint/conserve/Gates
-- mkdir -p "$d/$(dirname "$g")"
-- lean -o "$d/$g.olean" "$g.lean"
-- LEAN_PATH="$d" lean -DwarningAsError=true bench/deployment/footprint/idle/prompt/Cost.lean
import bench.deployment.footprint.conserve.Gates

namespace Cost

-- Matched work in each batch. Same construction as Gates.parse, before sorting.
def paired (a c b : Nat) (h : 0 < a + b) : Gates.Ratio := ⟨2 * c, a + b, h⟩

theorem swap (a c b : Nat) (h : 0 < a + b) :
    paired a c b h = paired b c a (by omega) := by
  simp [paired, Nat.add_comm a b]

-- The aggregate compares total candidate CPU to the mean of the two
-- control totals. Keep the raw numerators and denominators unreduced.
def aggregate (xs : List Gates.Ratio) : Bool :=
  decide ((xs.map Gates.Ratio.n).sum ≤ (xs.map Gates.Ratio.d).sum)

-- Both controls measure 100 units in every batch. Even without control
-- noise or different batch weights the two decisions can disagree.
def batch (c : Nat) := paired 100 c 100 (by decide)

theorem medianOnly :
    let xs := [99, 99, 99, 99, 104, 104].map batch
    Gates.cpu xs = true ∧ aggregate xs = false := by
  simp [Gates.cpu, List.mergeSort, List.merge, Gates.le, aggregate, batch, paired]

theorem totalOnly :
    let xs := [101, 101, 101, 101, 96, 96].map batch
    Gates.cpu xs = false ∧ aggregate xs = true := by
  simp [Gates.cpu, List.mergeSort, List.merge, Gates.le, aggregate, batch, paired]

end Cost
