import { createServer } from "node:http";

const items = new Map();
createServer(async (request, response) => {
    if (request.method === "PUT") {
        const parts = [];
        for await (const part of request) parts.push(part);
        if (request.trailers["x-note"] === "end") response.setHeader("X-Observed-Note", "yes");
        items.set(request.url, Buffer.concat(parts));
        response.writeHead(201);
        response.end();
    } else if (request.method === "GET" && items.has(request.url)) {
        response.end(items.get(request.url));
    } else {
        response.writeHead(404);
        response.end();
    }
}).listen(Number(process.argv[2]), "127.0.0.1");
