using System.Threading.Tasks;

sealed partial class Wire {
    static int Resource(string path) => path switch {
        "/health" or "/authority" or "/status/204" or "/status/205" or "/status/304" => 1,
        "/echo" or "/stream" or "/trailers" => 2,
        "/handoff" => 3,
        _ => 0
    };
    static int Verb(string method) => method switch {
        "GET"=>0, "HEAD"=>1, "POST"=>2, "OPTIONS"=>3, _=>4
    };

    async Task MethodReply(int status,int resource,bool close,bool tagged) {
        string allow=status is 405 or 204 ? $"Allow: {MethodTable.Allow(resource)}\r\n" : "";
        string size=status is 204 or 304 ? "" : "Content-Length: 0\r\n";
        if (status==416) size="Content-Range: bytes */3\r\n"+size;
        await Write(Start(status,close)+(tagged && status==304?Validator:"")+allow+size+"\r\n");
    }
}
