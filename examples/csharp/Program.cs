using Http11;

var options = new ServerOptions { Port = args.Length == 0 ? 8080 : int.Parse(args[0]) };

await HttpServer.ListenAsync(options, (request, cancellation) =>
{
    var response = (request.Method, request.Path) switch
    {
        ("GET" or "HEAD", "/") => HttpResponse.Text("Hello World!"),
        ("POST", "/echo") => new HttpResponse(200, request.Body),
        _ => HttpResponse.Text("Not found", 404)
    };
    return ValueTask.FromResult(response);
});
