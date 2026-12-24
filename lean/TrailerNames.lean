import TrailerEnvelope
import FieldWire

namespace TrailerNames
open Trailers ResponseHead TrailerEnvelope

-- RFC 9110 §§5.1, 5.6.2 and 6.6.2. The comma grammar applies to
-- declarations. The values of the announced fields remain opaque.
def token (name : Bytes) : Prop :=
  name ≠ [] ∧ ∀ b ∈ name, FieldWire.tchar b.toFin

def valid (fs : List Field) := ∀ f ∈ fs, token f.name

def members (acc : Bytes) : Bytes → List Bytes
  | [] => [FieldValue.trim acc]
  | b :: bs =>
    if b = 44 then FieldValue.trim acc :: members [] bs
    else members (acc ++ [b]) bs

theorem clean (b : UInt8) (h : FieldWire.tchar b.toFin) :
    b ≠ 44 ∧ FieldValue.ows b = false := by
  simp [FieldWire.tchar, FieldValue.ows] at *
  refine ⟨?_, ?_, ?_⟩ <;> rintro rfl <;> simp at h

theorem unchanged (n : Bytes) (h : ∀ b ∈ n, FieldValue.ows b = false) :
    n.dropWhile FieldValue.ows = n := by
  cases n with
  | nil => rfl
  | cons b bs => simp [List.dropWhile, h b (by simp)]

theorem trimToken (n : Bytes) (h : token n) : FieldValue.trim (32 :: n) = n := by
  have ok : ∀ b ∈ n, FieldValue.ows b = false := fun b hb => (clean _ (h.2 b hb)).2
  have rev : ∀ b ∈ n.reverse, FieldValue.ows b = false := by simpa using ok
  have pad := FieldValue.padding [32] n [] (by simp [FieldValue.ows]) (by simp)
  simp only [List.append_nil, List.cons_append, List.nil_append] at pad
  rw [pad]
  simp [FieldValue.trim, unchanged _ ok, unchanged _ rev]

theorem collect (acc n rest : Bytes) (ok : ∀ b ∈ n, b ≠ 44) :
    members acc (n ++ rest) = members (acc ++ n) rest := by
  induction n generalizing acc with
  | nil => simp
  | cons b bs ih =>
    simp only [List.forall_mem_cons] at ok
    simp [members, ok.1, ih _ ok.2]

theorem recover (fs : List Field) (ok : valid fs) (present : fs ≠ []) :
    members [] (32 :: join fs) = fs.map TrailerPairs.Field.name := by
  induction fs with
  | nil => contradiction
  | cons f fs ih =>
    have name := ok f (by simp)
    have noComma : ∀ b ∈ f.name, b ≠ 44 := fun b hb => (clean _ (name.2 b hb)).1
    rw [join, List.append_assoc]
    change members [32] (f.name ++ _) = _
    rw [collect _ _ _ noComma]
    cases fs with
    | nil => simpa [join, members] using trimToken f.name name
    | cons g gs =>
      have tail := ih (fun a ha => ok a (by simp [ha])) (by simp)
      change FieldValue.trim (32 :: f.name) :: members [] (32 :: join (g :: gs)) = _
      rw [trimToken _ name, tail]
      rfl

theorem subsequence (seen : List Bytes) (fs : List Field) : (first seen fs).Sublist fs := by
  induction fs generalizing seen with
  | nil => exact .slnil
  | cons f fs ih =>
    rw [first]
    split
    · exact (ih seen).cons f
    · exact (ih _).cons₂ f

def spelling (k : Bytes) (ns : List Bytes) :=
  ns.find? (fun name => name.map FieldValue.lower == k)

theorem earliest (seen : List Bytes) (fs : List Field) (k : Bytes) (fresh : k ∉ seen) :
    spelling k ((first seen fs).map TrailerPairs.Field.name) =
      spelling k (fs.map TrailerPairs.Field.name) := by
  induction fs generalizing seen with
  | nil => rfl
  | cons f fs ih =>
    rw [first]
    by_cases same : key f = k
    · rw [if_neg (by rwa [same])]
      simp [spelling, List.find?_cons, ← show key f = f.name.map FieldValue.lower from rfl, same]
    · have miss : (f.name.map FieldValue.lower == k) = false := by simpa [key] using same
      split
      · simpa only [spelling, List.map_cons, List.find?_cons, miss] using ih seen fresh
      · have next : k ∉ key f :: seen := by simp [Ne.symm same, fresh]
        simpa only [spelling, List.map_cons, List.find?_cons, miss] using ih _ next

-- A separate specification looks from the right. Prepending an earlier
-- spelling removes any later occurrence of that name from the result.
def distinct : List Field → List Bytes
  | [] => []
  | f :: fs => f.name :: (distinct fs).filter (fun n => n.map FieldValue.lower != key f)

theorem order (seen : List Bytes) (fs : List Field) :
    (first seen fs).map TrailerPairs.Field.name =
      (distinct fs).filter (fun n => n.map FieldValue.lower ∉ seen) := by
  induction fs generalizing seen with
  | nil => simp [first, distinct]
  | cons f fs ih =>
    rw [first, distinct, List.filter_cons]
    change _ = if (decide (key f ∉ seen)) then _ else _
    split
    next h =>
      rw [if_neg (by simp [h]), ih, List.filter_filter]
      congr 1
      funext n
      by_cases same : n.map FieldValue.lower = key f <;> simp [same, h]
    next h =>
      rw [if_pos (by simp [h]), List.map_cons, ih, List.filter_filter]
      congr 2
      funext n
      by_cases same : n.map FieldValue.lower = key f <;> simp [same]

def declared (pair : Bytes × Bytes) : List Bytes :=
  if pair.1.map FieldValue.lower = ascii "trailer" then members [] pair.2 else []

def read (bytes : Bytes) : Option (List Bytes × Bytes) := do
  let (hs, rest) ← TrailerPairs.read bytes
  return (hs.flatMap declared, rest)

def reserved (app : List Field) := ∀ f ∈ app, key f ≠ ascii "trailer"

theorem unrelated (app : List Field) (ok : reserved app) :
    (app.map raw).flatMap declared = [] := by
  induction app with
  | nil => rfl
  | cons f fs ih =>
    have miss : f.name.map FieldValue.lower ≠ ascii "trailer" := ok f (by simp)
    have tail := ih (fun a ha => ok a (by simp [ha]))
    rw [List.map_cons, List.flatMap_cons, tail]
    simp [declared, raw, miss]

theorem generated (d : Stamp) (early close : Bool) (app : List Field) (ok : reserved app) :
    ((leading d early close app).map raw).flatMap declared = [] := by
  have dt : declared (raw (date d)) = [] := by
    unfold declared
    exact if_neg (show (ascii "Date").map FieldValue.lower ≠ ascii "trailer" by decide)
  have conn : declared (raw connection) = [] := by decide
  cases early <;> cases close <;> simp [leading, dt, conn, unrelated app ok]

-- Start immediately after the status line. No header count or offset,
-- no list of expected trailer names, and no body length enter the decoder.
theorem bytes (d : Stamp) (early close : Bool) (app ts : List Field) (rest : Bytes)
    (ok : reserved app) (names : valid ts) (present : ts ≠ []) :
    read (write (headFields d early close app ts) ++ rest) = some (distinct ts, rest) := by
  have nz : first [] ts ≠ [] := by
    cases ts with
    | nil => contradiction
    | cons f fs => simp [first]
  have good : valid (first [] ts) := fun f hf => names f ((subsequence [] ts).subset hf)
  have adv : declared (raw (announcement ts)) = distinct ts := by
    unfold declared
    rw [if_pos (show (raw (announcement ts)).1.map FieldValue.lower = ascii "trailer" from
      (show (ascii "Trailer").map FieldValue.lower = ascii "trailer" by decide))]
    change members [] (32 :: join (first [] ts)) = _
    rw [recover _ good nz, order]
    simp
  have te : declared (raw transfer) = [] := by decide
  unfold read
  rw [ordered]
  simp [headFields, generated _ _ _ _ ok, adv, te]

theorem coverage (ts : List Field) (k : Bytes) :
    let keys := (distinct ts).map (List.map FieldValue.lower)
    keys.Nodup ∧ (k ∈ keys ↔ k ∈ ts.map key) ∧
      spelling k (distinct ts) = spelling k (ts.map TrailerPairs.Field.name) := by
  have h : (first [] ts).map TrailerPairs.Field.name = distinct ts := by simp [order]
  have eq : (distinct ts).map (List.map FieldValue.lower) = (first [] ts).map key := by
    rw [← h, List.map_map]
    rfl
  simp only [eq]
  exact ⟨once [] ts, by simp [membership], by rw [← h]; exact earliest _ _ _ (by simp)⟩

-- RFC 9110 §5.2. Two Trailer field lines and one comma-joined value
-- yield the same member sequence. This says nothing about other fields.
theorem combine (acc left right : Bytes) :
    members acc (left ++ 44 :: right) = members acc left ++ members [] right := by
  induction left generalizing acc with
  | nil => simp [members]
  | cons b bs ih =>
    by_cases comma : b = 44 <;> simp [members, comma, ih]

theorem splitLines (left right : Bytes) :
    declared (ascii "Trailer", left ++ 44 :: right) =
      declared (ascii "Trailer", left) ++ declared (ascii "Trailer", right) := by
  simp [declared, combine, show (ascii "Trailer").map FieldValue.lower = ascii "trailer" by decide]

-- The earlier delimiter-only Field type admits this collision. The RFC
-- token requirement is necessary even if every CRLF and colon is correct.
private def joinedName : Field := ⟨ascii "X-A, X-B", [], by decide, by decide, by decide⟩
private def twoNames : List Field :=
  [⟨ascii "X-A", [], by decide, by decide, by decide⟩,
   ⟨ascii "X-B", [], by decide, by decide, by decide⟩]

theorem ambiguous :
    (announcement [joinedName]).value = (announcement twoNames).value ∧
    distinct [joinedName] ≠ distinct twoNames ∧ ¬token joinedName.name := by
  refine ⟨by decide, by decide, fun h => ?_⟩
  exact (clean 44 (h.2 44 (by decide))).1 rfl

#print axioms ambiguous
#print axioms recover
#print axioms earliest
#print axioms order
#print axioms bytes
#print axioms coverage
#print axioms splitLines
end TrailerNames
