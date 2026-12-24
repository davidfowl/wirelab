using System;
using System.IO;

sealed partial class FixtureApplication {
    const string HealthTag="ok,v1";
    const string Validator="ETag: \""+HealthTag+"\"\r\n";
    struct Tags {
        public bool Present;
        bool star, hit, invalid;
        int empty;
        public void Push(string value,bool strong) {
            if (invalid) return;
            invalid=!Parse(value,strong);
        }
        bool Parse(string s,bool strong) {
            if (star) return false;
            if (s=="*") {
                if (Present) return false;
                Present=star=true;
                return true;
            }
            Present=true;
            int i=0;
            while (true) {
                while (i<s.Length && s[i] is ' ' or '\t') i++;
                if (i==s.Length || s[i]==',') {
                    if (++empty>16) return false;
                } else {
                    bool weak=s.AsSpan(i).StartsWith("W/",StringComparison.Ordinal);
                    if (weak) i+=2;
                    if (i==s.Length || s[i++]!='"') return false;
                    int start=i;
                    while (i<s.Length) {
                        int action=TagTable.Step(s[i]);
                        if (action==2) break;
                        if (action!=1) return false;
                        i++;
                    }
                    if (i==s.Length) return false;
                    hit|=(!strong || !weak) && s.AsSpan(start,i-start).SequenceEqual(HealthTag);
                    i++;
                    while (i<s.Length && s[i] is ' ' or '\t') i++;
                }
                if (i==s.Length) return true;
                if (s[i++]!=',') return false;
            }
        }
        public readonly bool Matches(bool current,bool tagged) {
            if (invalid) throw new InvalidDataException("Malformed entity-tag condition");
            return star ? current : tagged && hit;
        }
    }

    static int Condition(Tags required,Tags excluded,bool current,bool tagged,bool write,long ius,long ims) {
        bool fail=required.Present && !required.Matches(current,tagged);
        bool block=excluded.Matches(current,tagged);
        fail=DateGateTable.Step(!required.Present?0:fail?2:1,tagged && ius!=0 && ius<Modified?1:0)!=0;
        block=DateGateTable.Step(!excluded.Present?0:block?2:1,tagged && !write && ims>=Modified?1:0)!=0;
        return ConditionTable.Step((fail?2:0)+(block?1:0),write?1:0);
    }
}
