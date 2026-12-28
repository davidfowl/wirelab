// Checked single-client load for the task board. No retries or pipelining.
package main

import (
	"bufio"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"sort"
	"strings"
	"time"
)

type task struct{ tag, body string }
type stats struct {
	Counts               map[string]int
	WallNs, P50Ns, P99Ns int64
}
type board struct {
	addr      string
	tasks     [9]task
	revision  int
	conn      net.Conn
	reader    *bufio.Reader
	latencies []int64
	counts    map[string]int
}

func must(err error) {
	if err != nil {
		panic(err)
	}
}

func (b *board) request(key int, op, body string, chunked bool) {
	t := &b.tasks[key]
	method, status, want := op, 200, ""
	headers, data := "", ""
	switch op {
	case "PUT":
		status = 204
		headers = "If-Match: " + t.tag + "\r\n"
		if t.tag == "" {
			status = 201
			headers = "If-None-Match: *\r\n"
		}
		if chunked {
			headers += "Transfer-Encoding: chunked\r\n"
			data = "200\r\n" + body[:512] + "\r\n200\r\n" + body[512:] + "\r\n0\r\n\r\n"
		} else {
			headers += fmt.Sprintf("Content-Length: %d\r\n", len(body))
			data = body
		}
	case "GET":
		want = t.body
	case "HEAD":
	case "304":
		method, status = "GET", 304
		headers = "If-None-Match: " + t.tag + "\r\n"
	default:
		panic(op)
	}
	msg := fmt.Sprintf("%s /tasks/%d HTTP/1.1\r\nHost: example.org\r\n%s\r\n%s", method, key+1, headers, data)
	start := time.Now()
	_, err := io.WriteString(b.conn, msg)
	must(err)
	res, err := http.ReadResponse(b.reader, &http.Request{Method: method})
	must(err)
	actual, err := io.ReadAll(res.Body)
	must(err)
	must(res.Body.Close())
	tag := res.Header.Get("ETag")
	if res.StatusCode != status || res.Close || string(actual) != want ||
		(status == 200 && res.ContentLength != int64(len(t.body))) ||
		len(res.Header.Values("ETag")) != 1 || len(tag) < 3 || tag[0] != '"' || tag[len(tag)-1] != '"' ||
		(tag == t.tag) == (op == "PUT") {
		panic(fmt.Sprintf("task %d %s got %s, length %d, tag %q after %q", key+1, op, res.Status, res.ContentLength, tag, t.tag))
	}
	b.latencies = append(b.latencies, time.Since(start).Nanoseconds())
	b.counts[op]++
	if op == "PUT" {
		*t = task{tag, body}
	}
}

func (b *board) group(size int, reads []string, mixed bool) {
	conn, err := net.DialTimeout("tcp", b.addr, 3*time.Second)
	must(err)
	b.conn, b.reader = conn, bufio.NewReader(conn)
	must(conn.SetDeadline(time.Now().Add(10 * time.Second)))
	for range 900 / (1 + len(reads)) {
		key := b.revision % len(b.tasks)
		// A distinct same-length value for each edit, including the tiny case.
		prefix := fmt.Sprintf("%03x", b.revision)
		body := prefix + strings.Repeat("x", size-len(prefix))
		b.revision++
		b.request(key, "PUT", body, mixed)
		for _, op := range reads {
			b.request(key, op, "", false)
		}
	}
}

func main() {
	if len(os.Args) != 3 {
		panic("usage: client port case")
	}
	size := 1024
	var reads []string
	name := os.Args[2]
	switch name {
	case "put":
	case "one":
		reads = []string{"GET"}
	case "two":
		reads = []string{"GET", "GET"}
	case "tiny", "eight":
		if name == "tiny" {
			size = 3
		}
		for range 8 {
			reads = append(reads, "GET")
		}
	case "mixed":
		reads = []string{"GET", "GET", "GET", "GET", "GET", "HEAD", "HEAD", "304"}
	default:
		panic(name)
	}
	b := board{addr: "127.0.0.1:" + os.Args[1], counts: make(map[string]int), latencies: make([]int64, 0, 3600)}
	b.group(size, reads, name == "mixed")
	must(b.conn.Close())
	b.latencies = b.latencies[:0]
	clear(b.counts)
	input := bufio.NewScanner(os.Stdin)
	barrier := func(signal, command string) {
		fmt.Println(signal)
		if !input.Scan() || input.Text() != command {
			panic("barrier " + signal)
		}
	}
	barrier("ready", "go")
	start := time.Now()
	for i := range 4 {
		b.group(size, reads, name == "mixed")
		if i < 3 {
			must(b.conn.Close())
		}
	}
	wall := time.Since(start).Nanoseconds()
	barrier("done", "check")
	if len(b.latencies) != 3600 {
		panic("measured count")
	}
	sort.Slice(b.latencies, func(i, j int) bool { return b.latencies[i] < b.latencies[j] })
	result := stats{b.counts, wall, b.latencies[1799], b.latencies[3563]}
	b.counts = make(map[string]int)
	for key := range b.tasks {
		b.request(key, "GET", "", false)
	}
	must(b.conn.Close())
	must(json.NewEncoder(os.Stdout).Encode(result))
}
