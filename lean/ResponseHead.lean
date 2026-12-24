import FieldValue
import ResponseField
import ResponseBudget

namespace ResponseHead
open ResponseField TrailerPairs Trailers

abbrev ascii (s : String) : Bytes := s.toUTF8.data.toList
abbrev lengthName := ascii "Content-Length"

-- Calendar formatting is separate. The inputs required here are the
-- size of IMF-fixdate and the absence of embedded line delimiters.
structure Stamp where
  data : Bytes
  size : data.length = 29
  clean : ∀ b ∈ data, b ≠ 13 ∧ b ≠ 10

def date (d : Stamp) : Field :=
  ⟨ascii "Date", d.data, by decide, by decide, d.clean⟩

def connection : Field :=
  ⟨ascii "Connection", ascii "close", by decide, by decide, by decide⟩

def count (n : Nat) : Field where
  name := lengthName
  value := (ResponseLength.digits n).map UInt8.ofNat
  nonempty := by decide
  safeName := by decide
  safeValue := by
    intro b hb
    obtain ⟨k, mem, rfl⟩ := List.mem_map.mp hb
    have ok := (ResponseLength.rendered n).2.1 k mem
    unfold Decimal.valid at ok
    have repr : (UInt8.ofNat k).toNat = k := by
      simp [UInt8.toNat_ofNat, Nat.mod_eq_of_lt (show k < 256 by omega)]
    constructor <;> intro h <;> rw [h] at repr <;> simp at repr <;> omega

-- C# and Blood put Connection before custom fields. Rattle puts it after.
def leading (d : Stamp) (early close : Bool) (app : List Field) :=
  [date d] ++ (if early && close then [connection] else []) ++ app ++
    (if !early && close then [connection] else [])

def fields (d : Stamp) (early close length : Bool) (n : Nat) (app : List Field) :=
  leading d early close app ++ (if length then [count n] else [])

def write (fs : List Field) := TrailerPairs.write (fs.map spaced)
def raw (f : Field) := (f.name, (32 : UInt8) :: f.value)

theorem ordered (fs : List Field) (rest : Bytes) :
    TrailerPairs.read (write fs ++ rest) = some (fs.map raw, rest) := by
  unfold write
  rw [pairsAndSuffix]
  simp [Function.comp_def, raw, spaced]

theorem size (fs : List Field) :
    (write fs).length = (fs.map width).sum + 2 * fs.length + 2 := by
  induction fs with
  | nil => rfl
  | cons f fs ih =>
    unfold write TrailerPairs.write at *
    simp only [List.map_cons, show encode (render (spaced f) :: (fs.map spaced).map render) =
      (render (spaced f)).bytes ++ [13,10] ++ encode ((fs.map spaced).map render) by rfl,
      List.length_append, List.length_cons, List.length_nil, List.sum_cons, width] at *
    omega

theorem widths (d : Stamp) (early close length : Bool) (n : Nat) (app : List Field) :
    ((fields d early close length n app).map width).Perm
      (ResponseBudget.generated close length n ++ app.map width) := by
  have dt : width (date d) = 35 := by rw [ResponseField.measure]; simp [date, d.size]; rfl
  have conn : width connection = 17 := by decide
  have len : width (count n) = 16 + (ResponseLength.digits n).length := by
    rw [ResponseField.measure]
    simp [count, show lengthName.length = 14 by decide]
  cases early <;> cases close <;> cases length <;>
    simp [fields, leading, ResponseBudget.generated, dt, conn, len]
  exact List.perm_append_comm

-- Start with a validated status and method. The constructed field
-- section ends with a blank line. Measure the status line separately.
def start (s : Nat) : Bytes :=
  ascii "HTTP/1.1 " ++ [UInt8.ofNat (48+s/100), UInt8.ofNat (48+s/10%10),
    UInt8.ofNat (48+s%10), 32] ++ (if s = 200 then ascii "OK" else []) ++ [13,10]

theorem headSize (s : Nat) (fs : List Field) :
    (start s ++ write fs).length = ResponseBudget.headBytes s (fs.map width) := by
  rw [List.length_append, size]
  have header : (start s).length = if s = 200 then 17 else 15 := by
    unfold start
    split <;> rfl
  rw [header]
  simp [ResponseBudget.headBytes]
  omega

-- No precomputed field count or offset is passed into this reader.
-- The canonical writer owns Content-Length and always uses this spelling.
def lookup : List (Bytes × Bytes) → Option Bytes
  | [] => none
  | (k,v) :: rest => if k = lengthName then some v else lookup rest

theorem skip (fs : List Field) (tail : List (Bytes × Bytes))
    (ok : ∀ f ∈ fs, f.name ≠ lengthName) :
    lookup (fs.map raw ++ tail) = lookup tail := by
  induction fs with
  | nil => rfl
  | cons f fs ih =>
    rw [List.forall_mem_cons] at ok
    change lookup ((f.name, 32 :: f.value) :: (fs.map raw ++ tail)) = _
    rw [lookup, if_neg ok.1, ih ok.2]

def read (s : Nat) (head : Bool) (input : Bytes) : Option Bytes := do
  let (fs, rest) ← TrailerPairs.read input
  match lookup fs with
  | none => Outbound.receive s 0 head 1 rest
  | some (32 :: ds) =>
    let n ← Decimal.parse (ds.map UInt8.toNat)
    Outbound.receive s n head 2 rest
  | some _ => none

theorem digitsBack (n : Nat) :
    ((ResponseLength.digits n).map UInt8.ofNat).map UInt8.toNat = ResponseLength.digits n := by
  rw [List.map_map]
  refine (List.map_congr_left (g := id) ?_).trans (List.map_id _)
  intro b hb
  have h := (ResponseLength.rendered n).2.1 b hb
  unfold Decimal.valid at h
  simp [UInt8.toNat_ofNat, Nat.mod_eq_of_lt (show b < 256 by omega)]

theorem decode (d : Stamp) (early close : Bool) (s p n : Nat) (head : Bool)
    (app : List Field) (rest : Bytes) (small : n ≤ Decimal.limit)
    (reserved : ∀ f ∈ app, f.name ≠ lengthName) :
    read s head (write (fields d early close (decide (p ≥ 2)) n app) ++ rest) =
      ResponseLength.read s head (ResponseLength.finish n p rest) := by
  have dateOK : (date d).name ≠ lengthName := by change ascii "Date" ≠ lengthName; decide
  have connOK : connection.name ≠ lengthName := by decide
  have safe : ∀ f ∈ leading d early close app, f.name ≠ lengthName := by
    cases early <;> cases close <;> simp [leading, dateOK, connOK] <;> try exact reserved
    intro f hf
    rcases hf with m | rfl
    · exact reserved f m
    · exact connOK
  unfold read ResponseLength.read
  rw [ordered, ResponseLength.recover _ _ _ small, fields, List.map_append]
  simp only [Option.bind_eq_bind, Option.some_bind, skip _ _ safe]
  by_cases h : p ≥ 2
  · simp [-List.map_map, h, raw, count, lookup, digitsBack, (ResponseLength.roundTrip n).mpr small]
  · simp [h, lookup]

theorem digitLimit (k n : Nat) (positive : 0 < k) (small : n < 10 ^ k) :
    (ResponseLength.digits n).length ≤ k := by
  induction k generalizing n with
  | zero => omega
  | succ k ih =>
    rw [ResponseLength.digits]
    split
    · simp
    · rw [Nat.pow_succ] at small
      have pos : 0 < k := by
        cases k with
        | zero => simp at small; omega
        | succ => omega
      have short := ih (n / 10) pos (by omega)
      simp
      omega

theorem generatedFit (close length : Bool) (size : Nat) (small : size ≤ Decimal.limit) :
    ∀ w ∈ ResponseBudget.generated close length size, w ≤ 8192 := by
  have bound := digitLimit 8 size (by decide) (by unfold Decimal.limit at small; omega)
  cases close <;> cases length <;> simp [ResponseBudget.generated] <;> omega

-- Neither widths nor field order are supplied to this result. The app
-- fields need only pass the translated native line test. The wire count
-- includes Date, any Connection line, and the optional length.
theorem fitsHead (d : Stamp) (early close length : Bool) (s n cap : Nat)
    (app : List Field) (small : n ≤ Decimal.limit)
    (capacity : capacitySpec close length cap) :
    let fs := fields d early close length n app
    ResponseBudget.receiver s (fs.map width) = true ↔
      app.length ≤ cap ∧ (∀ f ∈ app, fieldSpec f.name.length f.value.length 1) ∧
      (start s ++ write fs).length ≤ 65536 := by
  intro fs
  have perm := widths d early close length n app
  have check := (ResponseBudget.exact s n close length cap _ _ capacity perm).2.2
  have ok : (∀ w ∈ fs.map width, w ≤ 8192) ↔ ∀ f ∈ app, fieldSpec f.name.length f.value.length 1 := by
    simp only [show fs = fields d early close length n app by rfl, perm.mem_iff,
      List.forall_mem_append, and_iff_right (generatedFit close length n small), List.forall_mem_map]
    have iff (f : Field) : width f ≤ 8192 ↔ fieldSpec f.name.length f.value.length 1 := by
      have pos := List.length_pos_iff.mpr f.nonempty
      by_cases h : f.name.length + 2 + f.value.length ≤ 8192 <;>
        simp [ResponseField.measure, ResponseField.unique, ResponseField.fits, pos, h]
    simp only [iff]
  rw [check, List.length_map, headSize, ok]

theorem boundary (d : Stamp) (early close head : Bool) (s p cap : Nat)
    (app : List Field) (body rest : Bytes)
    (native : outboundSpec s body.length head p) (accepted : p ≠ 0)
    (small : body.length ≤ Decimal.limit)
    (capacity : capacitySpec close (decide (p ≥ 2)) cap)
    (reserved : ∀ f ∈ app, f.name ≠ lengthName)
    (slots : app.length ≤ cap)
    (lines : ∀ f ∈ app, fieldSpec f.name.length f.value.length 1) :
    let fs := fields d early close (decide (p ≥ 2)) body.length app
    (start s ++ write fs).length ≤ 65536 →
      ResponseBudget.receiver s (fs.map width) = true ∧
      read s head (write fs ++ Outbound.send p body rest) = some rest := by
  intro fs bytes
  refine ⟨(fitsHead d early close _ s body.length cap app small capacity).mpr ⟨slots,lines,bytes⟩, ?_⟩
  unfold fs
  rw [decode _ _ _ _ _ _ _ _ _ small reserved]
  exact (Outbound.wireBoundary s head body rest p native accepted small).2.2

-- A size and count proof cannot detect a reversal of two equal-name
-- field lines. This holds even when their values have different widths.
theorem reversed (a b : Field) (rest : Bytes) (same : a.name = b.name)
    (different : a.value ≠ b.value) :
    (write [a,b]).length = (write [b,a]).length ∧
    TrailerPairs.read (write [a,b] ++ rest) ≠ TrailerPairs.read (write [b,a] ++ rest) := by
  rw [size, size, ordered, ordered]
  simp [raw, same, different, Nat.add_comm]

-- The state machine retains the partial line, even across CR and LF.
-- Once the blank line is seen it returns every remaining byte unmodified.
def receiveFields (packets : List Bytes) : Option (List (Bytes × Bytes) × Bytes) := do
  let (ls, tail) ← publish (packets.foldl feed (.scanning [] []))
  let pairs ← ls.mapM (separate [])
  return (pairs, tail)

theorem segmented (fs : List Field) (rest : Bytes) (packets : List Bytes)
    (cover : packets.flatten = write fs ++ rest) :
    receiveFields packets = some (fs.map raw, rest) := by
  have splitAll (xs : List Bytes) (q : State) :
      xs.foldl feed q = feed q xs.flatten := by
    induction xs generalizing q with
    | nil => rfl
    | cons x xs ih => rw [List.foldl_cons, List.flatten_cons, Trailers.split, ih]
  unfold receiveFields
  rw [splitAll, cover]
  exact ordered fs rest

-- Unlike raw fields, application values exclude surrounding SP and HTAB.
-- The writer-supplied separator SP disappears even for empty values.
def observe (packets : List Bytes) : Option (List (Bytes × Bytes) × Bytes) := do
  let (fs, rest) ← receiveFields packets
  return (fs.map FieldValue.normalize, rest)

theorem normalized (fs : List Field) (rest : Bytes) (packets : List Bytes)
    (cover : packets.flatten = write fs ++ rest) :
    observe packets = some (fs.map (fun f => FieldValue.normalize (f.name, f.value)), rest) := by
  have removeSpace (v : Bytes) : FieldValue.trim (32 :: v) = FieldValue.trim v := by
    simpa using FieldValue.padding [32] v [] (by simp [FieldValue.ows]) (by simp)
  unfold observe
  rw [segmented fs rest packets cover]
  simp [Function.comp_def, raw, FieldValue.normalize, removeSpace]

#print axioms normalized
#print axioms segmented
#print axioms reversed
#print axioms ordered
#print axioms fitsHead
#print axioms boundary
end ResponseHead
