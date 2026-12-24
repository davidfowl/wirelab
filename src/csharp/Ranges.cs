using System;

sealed partial class FixtureApplication {
    const string AcceptBytes="Accept-Ranges: bytes\r\n";
    struct Ranges {
        public string? Field, Guard;
        public int Begin, End;
        public void Push(string value) => Field=Field is null?value:"";
        public void IfRange(string value) => Guard=Guard is null?value:"";
        static int Number(ReadOnlySpan<char> digits,int n) {
            int value=0;
            foreach (char d in digits) {
                if (!char.IsAsciiDigit(d)) return -1;
                value=(int)Math.Min(n,10L*value+d-'0');
            }
            return value;
        }
        static bool Reversed(ReadOnlySpan<char> a,ReadOnlySpan<char> b) {
            a=a.TrimStart('0'); b=b.TrimStart('0');
            return a.Length==b.Length?a.SequenceCompareTo(b)>0:a.Length>b.Length;
        }
        bool Add(ReadOnlySpan<char> part,int n) {
            int dash=part.IndexOf('-');
            if (dash<0 || part.Length==1) return false;
            var left=part[..dash];
            var right=part[(dash+1)..];
            int a=Number(left,n), b=Number(right,n);
            if (a<0 || b<0) return false;
            if (left.IsEmpty) { a=n-b; b=n; }
            else if (right.IsEmpty) b=n;
            else {
                if (Reversed(left,right)) return false;
                if (b<n) b++;
            }
            if (a>=b) return true;
            if (End==0) { Begin=a; End=b; }
            else {
                if (a-End>63 || Begin-b>63) return false;
                Begin=Math.Min(a,Begin);
                End=Math.Max(b,End);
            }
            return true;
        }
        int Parse(int n) {
            if (n==0 || Field is null || !Field.StartsWith("bytes=",StringComparison.OrdinalIgnoreCase)) return 0;
            int count=0, empty=0;
            foreach (var segment in Field.AsSpan(6).Split(',')) {
                var part=Field.AsSpan(6)[segment].Trim(" \t");
                if (part.IsEmpty) { if (++empty>16) return 0; }
                else if (++count>16 || !Add(part,n)) return 0;
            }
            return count==0?0:End==0?1:2;
        }
        public int Select(int n) {
            if (Field is null) return 200;
            bool enabled=Guard is null || Guard=="\""+HealthTag+"\"" || HttpDate(Guard,DateTime.UtcNow)==Modified;
            return RangeGateTable.Step(Parse(n),enabled?1:0);
        }
    }
}
