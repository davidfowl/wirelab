module Http {
  const MaxHead: nat := 8192
  const MaxBody: nat := 1048576

  predicate Digit(c: char) { '0' <= c <= '9' }
  predicate Decimal(s: string) {
    |s| > 0 && forall i :: 0 <= i < |s| ==> Digit(s[i])
  }

  ghost function Value(s: string): int
    decreases |s|
  {
    if |s| == 0 then 0 else
      10 * Value(s[..|s|-1]) + (s[|s|-1] as int) - 48
  }

  // Saturate by rejecting before processing more digits.
  function Number(s: string, i: nat, n: nat): int
    requires i <= |s|
    decreases |s| - i
  {
    if n > MaxBody then -1
    else if i == |s| then n
    else if !Digit(s[i]) then -1
    else Number(s, i+1, 10*n + (s[i] as int) - 48)
  }

  lemma NumberSound(s: string, i: nat, n: nat)
    requires i <= |s| && n == Value(s[..i])
    requires forall k :: 0 <= k < i ==> Digit(s[k])
    ensures Number(s,i,n) != -1 ==>
      Decimal(s) || |s| == 0
    ensures Number(s,i,n) != -1 ==>
      Number(s,i,n) == Value(s) && 0 <= Value(s) <= MaxBody
    decreases |s| - i
  {
    if i < |s| && Digit(s[i]) && n <= MaxBody {
      assert s[..i+1][..i] == s[..i];
      assert s[..i+1][i] == s[i];
      NumberSound(s,i+1,10*n + (s[i] as int) - 48);
    } else if i == |s| {
      assert s[..i] == s;
    }
  }

  datatype Phase = Start | Fields(host: bool, length: int)
  datatype State = Head(phase: Phase, line: string, cr: bool, pos: nat)
                 | Body(left: nat, pos: nat)
                 | Done(pos: nat) | Reject(pos: nat)

  function Init(): State { Head(Start, "", false, 0) }
  predicate Terminal(q: State) { q.Done? || q.Reject? }

  function Lower(s: string): string {
    seq(|s|, i requires 0 <= i < |s| => if 'A' <= s[i] <= 'Z' then (s[i] as int + 32) as char else s[i])
  }
  predicate Target(s: string) {
    |s| > 0 && s[0] == '/' &&
    forall i :: 0 <= i < |s| ==>
      s[i] in "/-._~" || Digit(s[i]) || 'a' <= s[i] <= 'z' || 'A' <= s[i] <= 'Z'
  }
  predicate RequestLine(s: string) {
    |s| >= 14 && s[|s|-9..] == " HTTP/1.1" &&
    ((s[..4] == "GET " && Target(s[4..|s|-9])) ||
     (s[..5] == "POST " && Target(s[5..|s|-9])))
  }

  // Only two field names are admitted. No ignored framing extensions.
  function Line(p: Phase, s: string, end: nat): State {
    if p.Start? then
      if RequestLine(s) then Head(Fields(false,-1),"",false,end) else Reject(end)
    else if s == "" then
      if !p.host then Reject(end) else if p.length > 0 then Body(p.length,end) else Done(end)
    else if Lower(s) == "host: localhost" && !p.host then
      Head(Fields(true,p.length),"",false,end)
    else if |s| > 16 && Lower(s[..16]) == "content-length: " && p.length == -1 then
      var n := Number(s[16..],0,0);
      if n < 0 then Reject(end) else Head(Fields(p.host,n),"",false,end)
    else Reject(end)
  }

  function Step(q: State, c: char): State
    ensures Terminal(q) ==> Step(q,c) == q
    ensures !Terminal(q) ==> Step(q,c).pos == q.pos + 1
  {
    var e := q.pos + 1;
    if Terminal(q) then q
    else if q.Body? then if q.left <= 1 then Done(e) else Body(q.left-1,e)
    else if e > MaxHead then Reject(e)
    else if q.cr then if c == '\n' then Line(q.phase,q.line,e) else Reject(e)
    else if c == '\r' then Head(q.phase,q.line,true,e)
    else if c < ' ' || c > '~' then Reject(e)
    else Head(q.phase,q.line+[c],false,e)
  }

  ghost function Walk(q: State, input: string): State
    decreases |input|
  {
    if |input| == 0 then q else Walk(Step(q,input[0]),input[1..])
  }

  lemma Split(q: State, a: string, b: string)
    ensures Walk(q,a+b) == Walk(Walk(q,a),b)
    decreases |a|
  {
    if |a| > 0 {
      assert (a+b)[0] == a[0];
      assert (a+b)[1..] == a[1..]+b;
      Split(Step(q,a[0]),a[1..],b);
      assert Walk(q,a+b) == Walk(Step(q,a[0]),a[1..]+b);
      assert Walk(q,a) == Walk(Step(q,a[0]),a[1..]);
    } else {
      assert a+b == b;
    }
  }

  lemma Stable(q: State, s: string)
    requires Terminal(q)
    ensures Walk(q,s) == q
  {
    if |s| > 0 { Stable(q,s[1..]); }
  }

  lemma ExactBody(n: nat, start: nat, s: string)
    requires n > 0
    ensures Walk(Body(n,start),s) ==
      (if |s| >= n then Done(start+n) else Body(n-|s|,start+|s|))
    decreases n
  {
    if |s| > 0 {
      if n == 1 { Stable(Done(start+1),s[1..]); }
      else { ExactBody(n-1,start+1,s[1..]); }
    }
  }

  method Feed(q: State, input: string) returns (r: State)
    ensures r == Walk(q,input)
    ensures q.pos <= r.pos <= q.pos + |input|
    ensures !Terminal(r) ==> r.pos == q.pos + |input|
  {
    r := q;
    var i := 0;
    while i < |input| && !Terminal(r)
      invariant 0 <= i <= |input| && r.pos == q.pos + i
      invariant Walk(r,input[i..]) == Walk(q,input)
    {
      assert input[i..][1..] == input[i+1..];
      assert input[i..][0] == input[i];
      r := Step(r,input[i]);
      i := i+1;
    }
    if Terminal(r) { Stable(r,input[i..]); }
    else { assert input[i..] == ""; }
  }
  // A successful field transition either records the first Host, or
  // records the exact decimal value of the first Content-Length.
  lemma FieldSound(h: bool, len: int, s: string, e: nat)
    requires s != ""
    ensures var r := Line(Fields(h,len),s,e);
      r.Reject? ||
      (!h && Lower(s) == "host: localhost" &&
        r == Head(Fields(true,len),"",false,e)) ||
      (len == -1 && |s| > 16 && Lower(s[..16]) == "content-length: " &&
        Decimal(s[16..]) && 0 <= Value(s[16..]) <= MaxBody &&
        r == Head(Fields(h,Value(s[16..])),"",false,e))
  {
    if |s| > 16 {
      assert s[16..][..0] == "";
      NumberSound(s[16..],0,0);
    }
  }

  lemma EndOfFields(h: bool, len: int, e: nat, rest: string)
    requires -1 <= len <= MaxBody
    ensures Walk(Line(Fields(h,len),"",e),rest) ==
      (if !h then Reject(e) else if len <= 0 then Done(e)
       else if |rest| >= len then Done(e+len) else Body(len-|rest|,e+|rest|))
  {
    if !h { Stable(Reject(e),rest); }
    else if len <= 0 { Stable(Done(e),rest); }
    else { ExactBody(len,e,rest); }
  }

  lemma FirstStop(q: State, s: string, k: nat)
    requires k <= |s|
    requires q.pos + k < Walk(q,s).pos
    ensures !Terminal(Walk(q,s[..k]))
    decreases |s|
  {
    if Terminal(q) { Stable(q,s); }
    else if k > 0 {
      assert s[..k][1..] == s[1..][..k-1];
      assert s[..k][0] == s[0];
      FirstStop(Step(q,s[0]),s[1..],k-1);
    }
  }
}
