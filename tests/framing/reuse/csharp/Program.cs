using Http11;

// Port. Each reply repeats the target and the authority that its handler saw.
await HttpServer.ListenAsync(new ServerOptions { Port = int.Parse(args[0]) },
    (request, token) => ValueTask.FromResult(HttpResponse.Text($"{request.Target} {request.Authority}")));
