using System;

sealed partial class FixtureApplication {
    // A fixed test representation, with no dependency on filesystem timestamps.
    const long Modified=20000229123456;
    const string LastModified="Last-Modified: Tue, 29 Feb 2000 12:34:56 GMT\r\n";

    struct DateField {
        bool seen;
        public long Stamp { get; private set; }
        public void Push(string value) {
            Stamp=seen?0:HttpDate(value,DateTime.UtcNow);
            seen=true;
        }
    }
    static int Digits(ReadOnlySpan<char> part) {
        int n=0;
        foreach (char c in part) {
            if (!char.IsAsciiDigit(c)) return -1;
            n=n*10+(c-'0');
        }
        return n;
    }
    static readonly string[] Weekdays={"Sunday","Monday","Tuesday","Wednesday","Thursday","Friday","Saturday"};
    static readonly string[] Months={"Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"};

    static long HttpDate(ReadOnlySpan<char> s,DateTime reference) {
        ReadOnlySpan<char> weekday,month,clock;
        int day,year;
        bool shortYear=false;
        if (s.Length==29 && s[3]==',') {
            if (s[4]!=' ' || s[7]!=' ' || s[11]!=' ' || s[16]!=' ' || !s[25..].SequenceEqual(" GMT")) return 0;
            weekday=s[..3]; day=Digits(s[5..7]); month=s[8..11]; year=Digits(s[12..16]); clock=s[17..25];
        } else if (s.Length==24) {
            if (s[3]!=' ' || s[7]!=' ' || s[10]!=' ' || s[19]!=' ') return 0;
            weekday=s[..3]; month=s[4..7]; day=Digits(s[8]==' '?s[9..10]:s[8..10]);
            clock=s[11..19]; year=Digits(s[20..]);
        } else {
            int i=s.IndexOf(',');
            if (i<6 || i>9 || s.Length!=i+24 || s[i+1]!=' ') return 0;
            weekday=s[..i];
            var tail=s[(i+2)..];
            if (tail[2]!='-' || tail[6]!='-' || tail[9]!=' ' || !tail[18..].SequenceEqual(" GMT")) return 0;
            day=Digits(tail[..2]); month=tail[3..6]; year=Digits(tail[7..9]); clock=tail[10..18];
            shortYear=true;
        }
        int m=1;
        while (m<=12 && !month.SequenceEqual(Months[m-1])) m++;
        if (m>12 || year<0 || day<1 || day>31 || clock[2]!=':' || clock[5]!=':') return 0;
        int h=Digits(clock[..2]), min=Digits(clock[3..5]), sec=Digits(clock[6..]);
        if (h is <0 or >23 || min is <0 or >59 || sec is <0 or >60) return 0;
        long suffix=Suffix(m,day,h,min,sec);
        if (shortYear) {
            long today=Suffix(reference.Month,reference.Day,reference.Hour,reference.Minute,reference.Second);
            year=Century.Expand(reference.Year,today,suffix,year);
        }
        if (year<1900 || year>9999 || day>DateTime.DaysInMonth(year,m)) return 0;
        if (sec==60 && (h!=23 || min!=59 || day!=DateTime.DaysInMonth(year,m))) return 0;
        var expected=Weekdays[(int)new DateTime(year,m,day).DayOfWeek].AsSpan();
        if (!weekday.SequenceEqual(shortYear?expected:expected[..3])) return 0;
        return year*10000000000L+suffix;
    }
    static long Suffix(int m,int d,int h,int min,int sec) =>
        ((((m*100L+d)*100+h)*100+min)*100+sec);
}

static class Century {
    public static int Expand(int current,long today,long suffix,int yy) {
        int limit=current+(suffix<=today?50:49);
        return limit-(limit-yy)%100;
    }
}
