using System;
using System.IO;
using System.Net;
using System.Net.Sockets;

sealed partial class Wire {
    public static string SelectAuthority(string? target, string host) => target ?? host;
    static bool Component(ReadOnlySpan<char> text, bool path) {
        for (int i=0;i<text.Length;i++) {
            char c=text[i];
            if (c=='%') {
                if (text.Length-i<3 || !char.IsAsciiHexDigit(text[i+1]) || !char.IsAsciiHexDigit(text[i+2])) return false;
                i+=2;
            } else if (!char.IsAsciiLetterOrDigit(c) && !"-._~!$&'()*+;=".Contains(c)
                       && !(path && ",:@/?".Contains(c))) return false;
        }
        return true;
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
            int end=raw.IndexOfAny(['/','?'],start);
            if (end<0) end=raw.Length;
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
