using System;
using System.IO;

sealed partial class Wire {
    struct Expectations {
        int state, empty;
        public readonly bool Pending => state==1;
        public readonly bool Refused => state==2;

        public void Push(string s) {
            int i=0;
            void Space() { while (i<s.Length && s[i] is ' ' or '\t') i++; }
            void Word() {
                int start=i;
                while (i<s.Length && Token(s[i])) i++;
                if (i==start) throw new InvalidDataException();
            }
            void Assignment() {
                if (i==s.Length || s[i++]!='=') throw new InvalidDataException();
                if (i==s.Length || s[i]!='"') { Word(); return; }
                i++;
                // Line already rejected controls other than horizontal tab.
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
                    if (++empty>16) throw new InvalidDataException();
                } else {
                    int start=i;
                    Word();
                    bool bare=s.AsSpan(start,i-start).Equals("100-continue",StringComparison.OrdinalIgnoreCase);
                    if (i<s.Length && s[i]=='=') {
                        bare=false;
                        Assignment();
                        Space();
                        while (i<s.Length && s[i]==';') {
                            i++;
                            Space();
                            if (i==s.Length || s[i] is ';' or ',') continue;
                            Word();
                            Assignment();
                            Space();
                        }
                    }
                    state=InvitationTable.Step(state,bare?1:0);
                    Space();
                }
                if (i==s.Length) return;
                if (s[i++]!=',') throw new InvalidDataException();
            }
        }
    }
}
