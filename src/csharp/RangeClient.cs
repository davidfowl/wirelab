using System;
using System.IO;
using System.Threading;
using System.Threading.Tasks;

sealed partial class Wire {
    string? rangeValue;
    bool repeatedRange, multipartRange;

    partial void BeginRangeReply()
    {
        rangeValue = null;
        repeatedRange = multipartRange = false;
    }

    partial void ObserveRangeField(string name, string value)
    {
        if (name == "content-type")
        {
            int end = value.IndexOf(';');
            var media = end < 0 ? value.AsSpan() : value.AsSpan(0, end);
            multipartRange |= media.TrimEnd(" \t").Equals("multipart/byteranges", StringComparison.OrdinalIgnoreCase);
        }
        else if (name == "content-range")
        {
            repeatedRange = rangeValue != null;
            rangeValue = value;
        }
    }

    static int Offset(string s) {
        if (s.Length==0) throw new InvalidDataException();
        int n=0;
        foreach (char c in s) {
            if (!char.IsAsciiDigit(c)) throw new InvalidDataException();
            if (n<=Limit) n=Math.Min(Limit+1,10*n+c-'0');
        }
        return n;
    }
    static bool Fits(int first,int last,int a,int b,long size,int total,bool multipart) =>
        !multipart && first<=a && a<=b && b<=last && b-a+1==size && b<total;

    // Keep the guard synchronous. There is no async resumption point between
    // measuring the completed body, checking the interval and authorizing output.
    static Task PublishPartial(Stream output,BodyBuffer stage,int first,int last,
                               int a,int b,int total,bool multipart,CancellationToken token) {
        if (!Fits(first,last,a,b,stage.Length,total,multipart)) throw new InvalidDataException();
        return Emit(output,stage,206,a,b,token);
    }

    static async Task Emit(Stream output,BodyBuffer stage,int status,int a,int b,CancellationToken token) {
        await WriteSummaryAsync(output, token, stage.Length, status, status == 206 ? a : null, b);
        await output.WriteAsync(stage.Written,token);
    }

    Task PublishRange(int status,int first,int last,BodyBuffer stage,Stream output) {
        if (status==200 || (status==416 && rangeValue is null)) return Emit(output,stage,status,0,0,token);
        if (repeatedRange || rangeValue is null || !rangeValue.StartsWith("bytes ",StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException();
        var pair=rangeValue[6..].Split('/');
        if (pair.Length!=2) throw new InvalidDataException();
        if (status==416) {
            if (pair[0]!="*") throw new InvalidDataException();
            _=Offset(pair[1]);
            return Emit(output,stage,status,0,0,token);
        }
        if (status!=206) throw new InvalidDataException();
        var parts=pair[0].Split('-');
        if (parts.Length!=2) throw new InvalidDataException();
        int a=Offset(parts[0]), b=Offset(parts[1]);
        int total=pair[1]=="*"?Limit+1:Offset(pair[1]);
        return PublishPartial(output,stage,first,last,a,b,total,multipartRange,token);
    }

    public async Task GetRange(string port,string start,string stop,Stream output) {
        int first=Count(start),last=Count(stop);
        if (last<first) throw new InvalidDataException();
        await Write($"GET {FixtureOptions.HealthPath} HTTP/1.1\r\nHost: localhost:{port}\r\nRange: bytes={first}-{last}\r\nConnection: close\r\n\r\n");
        for (int i=0;i<=16;i++) {
            var (status,mode,size,_)=await Head(false);
            if (status<200) continue;
            if (status is not (200 or 206 or 416)) throw new InvalidDataException();
            using var stage=new BodyBuffer();
            await Pump(mode,size,stage,null);
            await PublishRange(status,first,last,stage,output);
            return;
        }
        throw new InvalidDataException("Too many interim responses");
    }
}
