// Let node:http frame the upload and parse both replies, including the trailers.
import assert from "node:assert/strict";
import { once } from "node:events";
import { Agent, request } from "node:http";

const [, , port, mode] = process.argv;
const agent = new Agent({ keepAlive: true, maxSockets: 1 });
const options = { host: "127.0.0.1", port: Number(port), agent };
let phase = "arguments";

try {
    assert(process.argv.length === 4 && ["fixed", "chunked"].includes(mode));
    assert(Number.isInteger(options.port) && options.port > 0 && options.port <= 65535);
    const chunked = mode === "chunked";
    const headers = {
        Connection: "TE", TE: "trailers", Expect: "100-continue",
        ...(chunked ? { "Transfer-Encoding": "chunked", Trailer: "X-End" } : { "Content-Length": 2 }),
    };

    phase = "continue";
    const post = request({ ...options, method: "POST", path: "/first", headers });
    post.once("continue", () => {
        console.log("continue");
        phase = "ack";
        post.write("a");
    });
    post.flushHeaders();
    const [reply] = await once(post, "response");
    assert.equal(phase, "ack", "final response before 100 Continue");
    assert.equal(reply.httpVersion, "1.1");
    assert.equal(reply.statusCode, 200);
    const original = post.socket;

    const parts = [];
    for await (const part of reply) {
        if (!parts.length) {
            assert(part.equals(Buffer.from("a")), "expected first byte before finishing the upload");
            console.log("ack");
            phase = "complete";
            post.write("b");
            if (chunked) post.addTrailers({ "X-End": "yes" });
            post.end();
        }
        parts.push(part);
    }
    assert(reply.complete);
    // RFC 9110 §6.5. A complete reply can report zero request trailers.
    // Keep that failure even if the response trailer and next GET succeed.
    const body = Buffer.concat(parts);
    const missing = chunked && body.equals(Buffer.from("abend:0"));
    if (missing) console.log("request-trailers:0");
    else assert(body.equals(Buffer.from(chunked ? "abend:1" : "abend:0")), "wrong reply body");
    assert.equal(reply.trailers["x-complete"], "yes");
    console.log(missing ? "response-trailer" : "complete");

    phase = "reused";
    const next = request({ ...options, method: "GET", path: "/next", headers: { Connection: "close" } });
    const [socket] = await once(next, "socket");
    assert(socket === original, "agent replaced the connection");
    next.end();
    const [successor] = await once(next, "response");
    assert.equal(successor.httpVersion, "1.1");
    assert.equal(successor.statusCode, 204);
    for await (const part of successor) assert.equal(part.length, 0);
    assert(successor.complete);
    console.log("reused");
    phase = "complete";
    assert(!missing, "expected one request trailer, handler reported zero");
} catch (error) {
    console.error(phase, error.message);
    process.exitCode = 1;
} finally {
    agent.destroy();
}
