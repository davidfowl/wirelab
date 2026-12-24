// Compare application visibility with Go's TestEarlyHints over HTTP/1.1.
package main

import (
	"bytes"
	"context"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"net/http/httptrace"
	"net/textproto"
	"os/exec"
	"strings"
	"time"
)

func serve(w http.ResponseWriter, r *http.Request) {
	if r.Proto != "HTTP/1.1" || r.Method != "GET" {
		w.WriteHeader(400)
		return
	}
	if r.URL.Path == "/1" {
		for _, name := range []string{"a", "b"} {
			w.Header().Add("Link", "</"+name+">; rel=preload")
			w.WriteHeader(http.StatusEarlyHints)
		}
		// The application chooses what belongs to the final section.
		w.Header().Del("Link")
	}
	w.Header().Set("X-Result", r.URL.Path)
	io.WriteString(w, r.URL.Path)
}

func goClient(server *httptest.Server) {
	client := server.Client()
	client.Timeout = 5 * time.Second
	for _, path := range []string{"/1", "/2"} {
		var hints []string
		trace := &httptrace.ClientTrace{Got1xxResponse: func(status int, h textproto.MIMEHeader) error {
			if status != 103 {
				return fmt.Errorf("unexpected status %d", status)
			}
			hints = append(hints, strings.Join(h.Values("Link"), ","))
			return nil
		}}
		req, err := http.NewRequestWithContext(httptrace.WithClientTrace(context.Background(), trace), "GET", server.URL+path, nil)
		if err != nil {
			panic(err)
		}
		res, err := client.Do(req)
		if err != nil {
			panic(err)
		}
		data, err := io.ReadAll(res.Body)
		res.Body.Close()
		want := ""
		if path == "/1" {
			want = "</a>; rel=preload|</a>; rel=preload,</b>; rel=preload"
		}
		if err != nil || strings.Join(hints, "|") != want || res.Proto != "HTTP/1.1" || res.StatusCode != 200 ||
			res.Header.Get("Link") != "" || res.Header.Get("X-Result") != path || string(data) != path {
			panic("Go trace or final response mismatch")
		}
	}
	fmt.Println("Go observed both 103 sections separately and two correct final replies")
}

func main() {
	server := httptest.NewServer(http.HandlerFunc(serve))
	defer server.Close()
	goClient(server)
	port := strings.TrimPrefix(server.URL, "http://127.0.0.1:")
	for _, program := range [][]string{
		{"dotnet", "examples/client/csharp/bin/Release/net11.0/ClientExample.dll"},
		{"examples/client/blood/client"},
		{"src/rattle/bazel-bin/client_example"},
	} {
		ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
		cmd := exec.CommandContext(ctx, program[0], append(program[1:], port, "sections", "GET", "GET")...)
		data, err := cmd.Output()
		cancel()
		if err != nil {
			panic(err)
		}
		for _, path := range []string{"/1", "/2"} {
			fields, rest, ok := bytes.Cut(data, []byte("\r\n\r\n\r\n"))
			prefix := []byte("200 2\n" + path)
			if !ok || !bytes.HasPrefix(rest, prefix) || bytes.Contains(bytes.ToLower(fields), []byte("link:")) ||
				!bytes.Contains(append(bytes.Clone(fields), '\r', '\n'), []byte("x-result:"+path+"\r\n")) {
				panic(fmt.Sprintf("wrong final reply %q", data))
			}
			data = rest[len(prefix):]
		}
		if len(data) != 0 {
			panic("extra output")
		}
		fmt.Println(program[0], "published two correct final replies without hint fields")
	}
}
