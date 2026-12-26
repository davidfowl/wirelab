using System;
using System.Buffers;
using System.IO;
using System.Net;
using System.Net.Sockets;

sealed partial class Wire {
    public static string SelectAuthority(string? target, string host) => target ?? host;
    // RFC 3986 §§2.1, 3.2.2, 3.3 and 3.4. Skip ordinary runs in a
    // component. Percent escapes still consume exactly two hex digits.
    const string HostAlphabet = AlphaNumeric + "-._~!$&'()*+;=";
    static readonly SearchValues<char> HostChars = SearchValues.Create(HostAlphabet);
    static readonly SearchValues<char> PathChars = SearchValues.Create(HostAlphabet + ",:@/?");

    static bool Component(ReadOnlySpan<char> text, bool path)
    {
        var allowed = path ? PathChars : HostChars;
        while (true)
        {
            int i = text.IndexOfAnyExcept(allowed);
            if (i < 0) return true;
            if (text[i] != '%' || text.Length - i < 3 ||
                !char.IsAsciiHexDigit(text[i + 1]) || !char.IsAsciiHexDigit(text[i + 2])) return false;
            // RFC 3986 §7.3. An encoded NUL can end a string early in whatever reads
            // the path next, so `%00` is refused here (#229). See spec/TARGETS.md.
            if (text[i + 1] == '0' && text[i + 2] == '0') return false;
            text = text[(i + 3)..];
        }
    }

    static bool Literal(ReadOnlySpan<char> text) {
        if (text[0] is 'v' or 'V') {
            int state=0;
            foreach (char c in text) {
                if (c>=128) return false;
                state=LiteralTable.Step(state,c);
                if (state==5) return false;
            }
            return state==4;
        }
        foreach (char c in text)
            if (!char.IsAsciiHexDigit(c) && c!=':' && c!='.') return false;
        return IPAddress.TryParse(text,out var ip) && ip.AddressFamily==AddressFamily.InterNetworkV6;
    }

    static bool Host(string authority, bool requirePort=false) {
        int end;
        if (authority.StartsWith('[')) {
            end=authority.IndexOf(']');
            if (end<2) return false;
            if (!Literal(authority.AsSpan(1,end-1))) return false;
            end++;
        } else {
            end=authority.IndexOf(':');
            if (end<0) end=authority.Length;
            if (end==0 || !Component(authority.AsSpan(0,end),false)) return false;
            // No label of a host name may be empty: no leading dot and no two dots in a
            // row. One trailing dot is the usual way to end a full name and stays.
            // RFC 3986 allows empty labels. nginx refuses `..` because a host often
            // becomes part of a path or a lookup key, and we refuse a leading dot too (#107).
            if (authority[0]=='.' || authority.AsSpan(0,end).Contains("..",StringComparison.Ordinal)) return false;
        }
        if (end==authority.Length) return !requirePort;
        if (authority[end++]!=':') return false;
        if (end==authority.Length) return !requirePort;
        int port=0;
        foreach (char c in authority.AsSpan(end)) {
            if (!char.IsAsciiDigit(c)) return false;
            port=port*10+(c-'0');
            if (port>65535) return false;
        }
        return true;
    }

    // RFC 9110 §7.4. A request for an https resource must arrive over a
    // connection secured for that origin. This listener speaks cleartext and
    // cannot tell a trusted gateway from anyone else, so it answers 421.
    // Call after Target has accepted the whole target. See spec/TARGETS.md.
    static bool Misdirected(string target) => target.StartsWith("https://",StringComparison.OrdinalIgnoreCase);

    static (string path,string? authority) Target(string method,string raw) {
        if (method=="CONNECT") {
            if (!Host(raw,true)) throw new InvalidDataException();
            return (raw,raw);
        }
        if (raw=="*" && method=="OPTIONS") return (raw,null);
        string? authority=null;
        if (!raw.StartsWith('/')) {
            int start=raw.StartsWith("http://",StringComparison.OrdinalIgnoreCase)?7:
                      raw.StartsWith("https://",StringComparison.OrdinalIgnoreCase)?8:0;
            if (start==0) throw new InvalidDataException();
            int separator = raw.AsSpan(start).IndexOfAny('/', '?');
            int end = separator < 0 ? raw.Length : start + separator;
            authority=raw[start..end];
            if (!Host(authority)) throw new InvalidDataException();
            raw=raw[end..];
        }
        if (!Component(raw,true)) throw new InvalidDataException();
        int query=raw.IndexOf('?');
        string path=query<0?raw:raw[..query];
        return (path.Length==0?"/":path,authority);
    }
}
