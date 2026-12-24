using System;
using System.Text;

static class Tests {
    public static void Run() {
        const string request = "GET / HTTP/1.1\r\n";
        const string host = "Host: localhost\r\n";
        const string head = request + host;
        const string get = head + "\r\n";
        const string post = "POST /x HTTP/1.1\r\ncOnTeNt-LeNgTh: 4\r\nHOST: localhost\r\n\r\n";
        int count = 0;
        void Check(string wire, string expected, int? boundary = null) {
            byte[] bytes = Encoding.Latin1.GetBytes(wire);
            for (int i = 0; i <= bytes.Length; ++i) {
                var f = new Framer();
                int a = f.Feed(bytes.AsSpan(0,i));
                int b = f.Feed(bytes.AsSpan(i));
                if (f.Status != expected || a+b != f.Position ||
                    (boundary.HasValue && f.Position != boundary) ||
                    a != Math.Min(i, f.Position) || b != Math.Max(0,f.Position-i))
                    throw new Exception($"split {i}, got {f.Status} at {f.Position}, wanted {expected} {boundary}");
                ++count;
            }
        }
        Check(get+get,"done",get.Length);
        Check(post+"\0\xff\r\n"+get,"done",post.Length+4);
        Check(post+"abc","need-more",post.Length+3);
        Check(head+"Content-Length: 0\r\n\r\n","done",head.Length+21);
        Check(request+"\r\n","reject");
        Check(head+host+"\r\n","reject");
        Check(head+"Content-Length: 1\r\nContent-Length: 1\r\n\r\n","reject");
        Check(head+"Transfer-Encoding: chunked\r\n\r\n","reject");
        Check(head+"Content-Length: 1048577\r\n\r\n","reject");
        Check(head+"Content-Length: 1x\r\n\r\n","reject");
        Check(head+"Content-Length: 1048576\r\n\r\n","need-more");
        Check(get.Replace("\r\n","\n"),"reject");
        Check(head+"\r","need-more");
        var limit = new Framer();
        limit.Feed(Encoding.ASCII.GetBytes(new string('a', 8193)));
        if (limit.Status != "reject" || limit.Position != 8193) throw new Exception("head limit");
        Console.WriteLine($"Passed {count} split cases and header limit check");
    }
}
