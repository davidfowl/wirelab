using Http11;

var options = new ServerOptions
{
    Port = args.Length == 0 ? 8080 : int.Parse(args[0]),
    MaxBodyBytes = 1 << 20
};
var tasks = new TaskBoard();
var jobs = new LiveJob();

await HttpServer.ListenAsync(options, (request, body, _) => request.Path switch
{
    "/jobs" or "/jobs/events" => jobs.HandleAsync(request, body),
    _ when request.Path.StartsWith("/tasks/", StringComparison.Ordinal) => tasks.HandleAsync(request, body),
    _ => ValueTask.FromResult(new HttpResponse(404))
});
