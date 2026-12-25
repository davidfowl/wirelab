// Each finding on node:http with default settings, without the kit.
// Prints one line per finding and exits 1 if Node no longer behaves this way.
import { createServer } from "node:http";
import { connect } from "node:net";
import { once } from "node:events";

const wait = ms => new Promise(resolve => setTimeout(resolve, ms));

async function open(options, handler) {
    const server = createServer(options, handler);
    server.listen(0, "127.0.0.1");
    await once(server, "listening");
    const peer = connect(server.address().port, "127.0.0.1");
    peer.on("error", () => {});
    await once(peer, "connect");
    return { server, peer };
}

// Collect everything until the server closes or stays quiet for `quiet` ms.
async function collect(peer, quiet) {
    const parts = [];
    let last = Date.now(), closed = false;
    peer.on("data", part => { parts.push(part); last = Date.now(); });
    peer.on("close", () => { closed = true; });
    while (!closed && Date.now() - last < quiet) await wait(10);
    peer.destroy();
    return { data: Buffer.concat(parts), closed };
}

const get = (path, more = "") => `GET ${path} HTTP/1.1\r\nHost: test\r\n${more}\r\n`;
const results = [];
const report = (name, seen, detail) => { results.push(seen); console.log(`${seen ? "seen" : "NOT SEEN"}  ${name}: ${detail}`); };

{
    // A handler that sends less than it declared.
    const { server, peer } = await open({}, (request, response) => {
        if (request.url === "/short") response.setHeader("Content-Length", 3);
        response.end("a");
    });
    peer.write(get("/short") + get("/next", "Connection: close\r\n"));
    const { data } = await collect(peer, 1000);
    server.close();
    const body = data.toString("latin1").split("\r\n\r\n")[1];
    report("short response desynchronizes the connection", body.startsWith("aHT"),
        `a client reads the declared three bytes as ${JSON.stringify(body.slice(0, 3))}`);
}

for (const stop of [false, true]) {
    // A finished handler whose bytes are still on their way to a slow reader.
    const size = 16 * 1024 * 1024;
    const { server, peer } = await open({}, (request, response) => {
        response.setHeader("Content-Length", size);
        response.end(Buffer.alloc(size, "w"));
    });
    peer.write(get("/"));
    await once(peer, "readable");
    await wait(200);
    if (stop) server.close();
    const { data } = await collect(peer, 1000);
    server.close();
    const count = data.length - data.indexOf("\r\n\r\n") - 4;
    if (stop) report("close() cuts a response that is still being sent", count < size, `${count} of ${size} bytes arrived`);
    else if (count !== size) throw new Error(`control failed, ${count} bytes without close()`);
}

for (const stop of [false, true]) {
    // An upload that stalls, with a 300 ms request timeout.
    const limits = { requestTimeout: 300, headersTimeout: 300, connectionsCheckingInterval: 25 };
    const { server, peer } = await open(limits, request => { request.on("error", () => {}); request.resume(); });
    peer.write("POST / HTTP/1.1\r\nHost: test\r\nContent-Length: 4\r\n\r\na");
    await once(server, "request");
    if (stop) server.close();
    const { data, closed } = await collect(peer, 1500);
    server.closeAllConnections();
    server.close();
    if (stop) report("close() turns off the request timeout", !closed, closed ? "closed" : "still open after 1500 ms with a 300 ms limit");
    else if (!data.toString().startsWith("HTTP/1.1 408")) throw new Error("control failed, no 408 without close()");
}

{
    // A client that has sent part of its next request head.
    const { server, peer } = await open({}, (request, response) => response.end("ok"));
    peer.write(get("/") + "GET /next HTTP/1.1\r\nHost:");
    await once(peer, "readable");
    await wait(100);
    server.close();
    const { closed } = await collect(peer, 1500);
    server.closeAllConnections();
    report("close() waits for a half-sent request head", !closed, closed ? "closed" : "still open after 1500 ms");
}

{
    // A POST and a GET in one write. The GET handler starts first.
    const order = [];
    const { server, peer } = await open({}, async (request, response) => {
        if (request.method === "POST") for await (const _ of request) { /* read the upload */ }
        order.push(request.method);
        response.end();
    });
    peer.write("POST / HTTP/1.1\r\nHost: test\r\nContent-Length: 1\r\n\r\na" + get("/", "Connection: close\r\n"));
    await collect(peer, 1000);
    server.close();
    report("a pipelined GET runs before the POST ahead of it finishes reading", order[0] === "GET", order.join(" then "));
}

{
    const { server, peer } = await open({}, (request, response) => response.end("ok"));
    peer.write(get("/", "Connection: close\r\n").replace("HTTP/1.1", "HTTP/1.2"));
    const { data } = await collect(peer, 1000);
    server.close();
    report("HTTP/1.2 is refused", data.toString().startsWith("HTTP/1.1 400"), data.toString().split("\r\n")[0]);
}

process.exit(results.every(Boolean) ? 0 : 1);
