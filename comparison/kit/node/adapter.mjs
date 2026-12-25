// Conformance kit adapter over node:http. The library owns all HTTP parsing,
// framing and persistence. Handlers only produce the profile's content.
import { createServer } from "node:http";
import { writeSync } from "node:fs";
import { createInterface } from "node:readline";

const BODY = 16 * 1024 * 1024;
const say = text => writeSync(1, text + "\n");

// One write per call, each awaited so that the library can emit it.
const write = (response, text) => new Promise((resolve, reject) =>
    response.write(text, error => (error ? reject(error) : resolve())));

async function readAll(request) {
    const parts = [];
    for await (const part of request) parts.push(part);
    return Buffer.concat(parts);
}

function refuse(response) {
    if (response.headersSent || response.destroyed) return;
    response.writeHead(400, { "Content-Length": 0 });
    response.end();
}

function offersTrailers(request) {
    const nominated = (request.headers.connection ?? "").split(",").some(v => v.trim().toLowerCase() === "te");
    return nominated && (request.headers.te ?? "").toLowerCase() === "trailers";
}

const pair = async response => {
    await write(response, "a");
    response.write("");
    await write(response, "\r\n");
};

async function streams(request, response, path) {
    const lengths = { "/stream/fixed": 3, "/stream/short": 3, "/stream/over": 2 };
    if (path in lengths) response.setHeader("Content-Length", lengths[path]);
    if (request.method === "HEAD") return response.end();
    switch (path) {
    case "/stream":
    case "/stream/fixed":
        await pair(response);
        break;
    case "/stream/empty":
        response.flushHeaders();
        response.write("");
        break;
    case "/stream/short":
        await write(response, "a");
        break;
    case "/stream/over":
        // Ignore both failures, as the profile asks.
        for (const text of ["a", "bc", "b"]) await write(response, text).catch(() => {});
        break;
    case "/stream/fail":
        await write(response, "a");
        response.destroy();
        return;
    case "/stream/tail":
    case "/stream/tail-short": {
        const offered = offersTrailers(request);
        if (offered) response.setHeader("Trailer", "X-End");
        else response.setHeader("Content-Length", 3);
        await (path === "/stream/tail" ? pair(response) : write(response, "a"));
        if (offered) response.addTrailers({ "X-End": "yes" });
        break;
    }
    default:
        response.writeHead(404);
    }
    response.end();
}

function server(port) {
    createServer(async (request, response) => {
        try {
            if (request.url === "/echo" && request.method === "POST") {
                let data;
                try {
                    data = await readAll(request);
                } catch {
                    return refuse(response);
                }
                if (request.trailers["x-note"] === "end") response.setHeader("X-Observed-Note", "yes");
                response.setHeader("Content-Length", data.length);
                response.end(data);
            } else if (request.url === "/") {
                response.end("Hello World!");
            } else if (request.url === "/ok") {
                response.end();
            } else {
                await streams(request, response, request.url);
            }
        } catch (error) {
            console.error(error);
            response.destroy();
        }
    }).listen(port, "127.0.0.1");
}

// Take exactly one byte from the paused stream.
function readOne(request) {
    return new Promise((resolve, reject) => {
        const attempt = () => {
            const data = request.read(1);
            if (data === null) return;
            done();
            resolve(data[0]);
        };
        const fail = error => { done(); reject(error ?? new Error("early end")); };
        const done = () => {
            request.off("readable", attempt);
            request.off("error", fail);
            request.off("end", fail);
        };
        request.on("readable", attempt);
        request.on("error", fail);
        request.on("end", fail);
        attempt();
    });
}

function requestBody(action) {
    const host = createServer(async (request, response) => {
        if (request.url === "/next") {
            say("next");
            response.writeHead(204, { Connection: "close" });
            return response.end();
        }
        say("head");
        try {
            if (await readOne(request) !== 97) return refuse(response);
            say("first");
            if (action === "stop") {
                say("partial");
                response.writeHead(200, { "Content-Length": 0, Connection: "close" });
                return response.end();
            }
            const rest = await readAll(request);
            if (action === "read" && rest.toString() !== "bc") return refuse(response);
        } catch {
            return refuse(response);
        }
        say(`complete ${Object.keys(request.trailers).length}`);
        response.setHeader("Content-Length", 0);
        response.end();
    });
    host.on("connection", socket => socket.on("close", () => process.exit(0)));
    host.listen(0, "127.0.0.1", () => say(String(host.address().port)));
}

async function shutdown(port, grace, body) {
    const lines = createInterface({ input: process.stdin })[Symbol.asyncIterator]();
    const expect = async (...allowed) => {
        const { value } = await lines.next();
        if (!allowed.includes(value)) throw new Error(`unexpected control line ${value}`);
        return value;
    };
    for (const [generation, probe] of ["ok", "new"].entries()) {
        let release;
        const released = new Promise(resolve => { release = () => resolve(true); });
        const running = new Set();
        let next = 0;
        const handle = async (request, response) => {
            const gone = new Promise(resolve => response.on("close", () => resolve(false)));
            if (request.url === "/probe") return response.end(probe);
            if (request.url === "/next") { next++; return response.end(); }
            if (request.url === "/held") {
                say("entered");
                if (await Promise.race([released, gone])) response.end("done");
            } else if (request.url === "/stream") {
                response.write("d");
                if (await Promise.race([released, gone])) response.end("one");
            } else if (request.url === "/echo") {
                try {
                    response.end(await readAll(request));
                } catch {
                    refuse(response);
                }
            } else if (request.url === "/pull") {
                try {
                    await readOne(request);
                    say("reading");
                    await readAll(request);
                    say(`complete ${Object.keys(request.trailers).length}`);
                } catch {
                    say("failed");
                }
                response.end("done");
            } else {
                const id = request.url.split("/")[2];
                response.setHeader("Content-Length", BODY);
                say("writing");
                const sent = new Promise(resolve => response.end(Buffer.alloc(BODY, id ?? "w"), () => resolve(true)));
                const done = await Promise.race([sent, gone]);
                if (id) say(`${done ? "written" : "interrupted"} ${id}`);
            }
        };
        // Node checks its request timeout on an interval. The default is 30 s.
        const limits = body ? { requestTimeout: body, headersTimeout: body, connectionsCheckingInterval: 25 } : {};
        const host = createServer(limits, (request, response) => {
            const work = handle(request, response).catch(console.error).finally(() => running.delete(work));
            running.add(work);
        });
        await new Promise(resolve => host.listen(port, "127.0.0.1", resolve));
        say("ready");
        await expect("stop");
        let outcome = "Drained";
        const drained = new Promise(resolve => host.close(resolve));
        const timer = setTimeout(() => { outcome = "TimedOut"; host.closeAllConnections(); }, grace);
        if (!generation) {
            say("draining");
            if (await expect("release", "wait") === "release") release();
        }
        await drained;
        clearTimeout(timer);
        await Promise.all(running);
        say(`stopped ${outcome} ${next}`);
        if (!generation) await expect("restart");
    }
    process.exit(0);
}

const args = process.argv.slice(2);
if (args[0] === "--request-body") requestBody(args[1]);
else if (args[0] === "--shutdown") await shutdown(...args.slice(1).map(Number));
else server(Number(args[0]));
