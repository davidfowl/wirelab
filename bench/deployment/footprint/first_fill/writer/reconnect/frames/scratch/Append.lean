import SplitLine
import Growth
import GrowthInput

/- The split reader records content in reverse. The pool stores it in wire
   order. Relate the two after either successful append in ReadMore. -/
namespace LineGrowth
open StrictLine SplitLine

def encode (xs : Bytes) : Growth.Bytes := xs.map (fun b => UInt8.ofNat b.val)

def holds (old : Growth.Bytes) (rev : Bytes) :=
  rev.length ≤ old.length ∧ old.take rev.length = encode rev.reverse

-- Constants are extracted from the exact helper and line limit in the DLL.
theorem request (n : Nat) : GrowthInput.rent n = Growth.rent n := by rfl

def save (old fresh : Growth.Bytes) (count : Nat) (xs : Bytes) :=
  Growth.write (Growth.storage old fresh count (count + xs.length)) count (encode xs)

theorem save_holds (old fresh : Growth.Bytes) (rev xs : Bytes)
    (prior : holds old rev) (limit : rev.length + xs.length ≤ GrowthInput.cap)
    (pool : GrowthInput.rent (rev.length + xs.length) ≤ fresh.length) :
    holds (save old fresh rev.length xs) (xs.reverse ++ rev) := by
  rw [request] at pool
  have size : (encode xs).length = xs.length := by simp [encode]
  change rev.length + xs.length ≤ 8192 at limit
  have h := Growth.append old fresh (encode xs) rev.length prior.1
    (by rw [size]; exact limit) (by rw [size]; exact pool)
  dsimp only at h
  rw [size] at h
  unfold holds save
  rw [List.length_append, List.length_reverse, Nat.add_comm xs.length rev.length]
  refine ⟨by rw [h.2.1]; exact h.1, ?_⟩
  rw [h.2.2, prior.2]
  simp [encode]

-- The scanned path takes the smaller of the checked run and the space
-- remaining. Even a pool bucket larger than cap cannot extend that run.
def scannedBytes (cap : Nat) (s : Loop) :=
  s.buf.take (min (span s.stop s.buf) (cap - s.rev.length))

theorem scanned (old fresh : Growth.Bytes) (s : Loop) (cap : Nat)
    (prior : holds old s.rev) (good : Good cap s) (bound : cap ≤ GrowthInput.cap)
    (pool : GrowthInput.rent (s.rev.length + (scannedBytes cap s).length) ≤ fresh.length) :
    holds (save old fresh s.rev.length (scannedBytes cap s)) (copy cap s).rev := by
  apply save_holds old fresh s.rev (scannedBytes cap s) prior _ pool
  have fit := good.1
  simp only [scannedBytes, List.length_take]
  omega

-- The scalar path consumes one octet when the table says to append.
theorem scalar (old fresh : Growth.Bytes) (s : Loop) (b : Octet) (rest : Bytes) (cap : Nat)
    (prior : holds old s.rev) (input : s.buf = b :: rest)
    (content : StrictLineIL.compiled b s.cr = 1)
    (fits : s.rev.length < cap) (bound : cap ≤ GrowthInput.cap)
    (pool : GrowthInput.rent (s.rev.length + 1) ≤ fresh.length) :
    byte cap s = .next { s with rev := b :: s.rev, buf := rest } ∧
      holds (save old fresh s.rev.length [b]) (b :: s.rev) := by
  refine ⟨by simp [byte, input, content, fits], ?_⟩
  exact save_holds old fresh s.rev [b] prior (by simp; omega) pool

end LineGrowth
