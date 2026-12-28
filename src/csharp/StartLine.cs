using System;
using System.IO;

static class StatusDigits {
    public static int Combine(int a,int b,int c) => a*100+b*10+c;
}

sealed partial class Wire {
    static int VersionError(ReadOnlySpan<char> v) {
        if (v.Length!=8 || !v[..5].SequenceEqual("HTTP/") || v[6]!='.' ||
            !char.IsAsciiDigit(v[5]) || !char.IsAsciiDigit(v[7])) return 400;
        return VersionTable.Step(v[5]-'0',v[7]-'0');
    }

    // Apache and Tinyproxy still answer CONNECT this way (comparison/forward_proxies).
    static bool LegacyReply(string s) => s.StartsWith("HTTP/1.0 ", StringComparison.Ordinal);

    static int Status(string s) {
        if (s.Length<13 || (!LegacyReply(s) && VersionError(s.AsSpan(0,8))!=0) || s[8]!=' ' || s[12]!=' ' ||
            !char.IsAsciiDigit(s[9]) || !char.IsAsciiDigit(s[10]) || !char.IsAsciiDigit(s[11]))
            throw new InvalidDataException("Invalid status line");
        int n=StatusDigits.Combine(s[9]-'0',s[10]-'0',s[11]-'0');
        if (n is <100 or >599) throw new InvalidDataException("Invalid status");
        // RFC 9110 §15.2. HTTP/1.0 has no interim reply and no switch.
        if (n<200 && LegacyReply(s)) throw new InvalidDataException("Interim reply in HTTP/1.0");
        return n;
    }
}
