using System;
using System.IO;

sealed partial class Wire {
    // One state per head. Fields are pushed in arrival order before body selection.
    struct TransferChain {
        int state, blanks;
        bool present;
        public bool Unsupported { get; private set; }

        public readonly Transfer Finish() => state switch {
            0 when !present => Transfer.Absent,
            1 or 3 => Transfer.Other,
            2 => Transfer.Chunked,
            _ => throw new InvalidDataException("Invalid transfer coding sequence")
        };

        public bool Willing { get; private set; }

        static bool Quality(ReadOnlySpan<char> q) {
            if (q.Length is <1 or >5 || q[0] is not ('0' or '1')) return false;
            if (q.Length==1) return true;
            if (q[1]!='.') return false;
            char max=q[0]=='1'?'0':'9';
            for (int n=2;n<q.Length;n++)
                if (q[n]<'0' || q[n]>max) return false;
            return true;
        }

        public void Push(string s, bool preferences=false) {
            present=true;
            int i=0;
            void Space() { while (i<s.Length && s[i] is ' ' or '\t') i++; }
            void Word() {
                int start=i;
                while (i<s.Length && Token(s[i])) i++;
                if (start==i) throw new InvalidDataException();
            }
            void Value() {
                if (i==s.Length || s[i]!='"') { Word(); return; }
                i++;
                // Line has already excluded CTLs other than HTAB.
                while (i<s.Length) {
                    char c=s[i++];
                    if (c=='"') return;
                    if (c=='\\') i++;
                }
                throw new InvalidDataException();
            }
            while (true) {
                Space();
                if (i==s.Length || s[i]==',') {
                    if (++blanks>16) throw new InvalidDataException();
                } else {
                    int begin=i;
                    Word();
                    bool chunk=s.AsSpan(begin,i-begin).Equals("chunked",StringComparison.OrdinalIgnoreCase);
                    bool trailer=preferences && s.AsSpan(begin,i-begin).Equals("trailers",StringComparison.OrdinalIgnoreCase);
                    if (preferences && chunk) throw new InvalidDataException();
                    bool weighted=false;
                    Space();
                    while (i<s.Length && s[i]==';') {
                        if (chunk || trailer || weighted) throw new InvalidDataException();
                        i++;
                        Space();
                        int name=i;
                        Word();
                        weighted=preferences && s.AsSpan(name,i-name).Equals("q",StringComparison.OrdinalIgnoreCase);
                        if (!weighted) Space();
                        if (i==s.Length || s[i++]!='=') throw new InvalidDataException();
                        if (!weighted) Space();
                        int value=i;
                        Value();
                        if (weighted && !Quality(s.AsSpan(value,i-value))) throw new InvalidDataException();
                        Space();
                    }
                    if (preferences) Willing|=trailer;
                    else {
                        state=CodingTable.Step(state,chunk?1:0);
                        Unsupported|=!chunk;
                    }
                }
                if (i==s.Length) return;
                if (s[i++]!=',') throw new InvalidDataException();
            }
        }
    }
}
