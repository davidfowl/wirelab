// The soak's host on Go's net/http. Usage: port workers budget. See ../README.md.
package main

import (
	"context"
	"fmt"
	"io"
	"net/http"
	"os"
	"runtime/debug"
	"strconv"
	"strings"
	"sync/atomic"
	"time"
)

const largest, brief = 4 << 20, 2 * time.Second

var free atomic.Int64

// Hold room for the whole body before the first read, which is what sends 100 Continue.
func sum(w http.ResponseWriter, r *http.Request) {
	size := r.ContentLength
	if size < 0 {
		size = largest
	}
	if size > largest || free.Add(-size) < 0 {
		free.Add(size)
		reply(w, 503, "")
		return
	}
	defer free.Add(size)
	body, err := io.ReadAll(http.MaxBytesReader(w, r.Body, largest))
	if err != nil {
		panic(http.ErrAbortHandler)
	}
	var total uint32
	for _, b := range body {
		total = total*31 + uint32(b)
	}
	reply(w, 200, fmt.Sprintf("%d %d", len(body), total))
}

func reply(w http.ResponseWriter, status int, text string) {
	w.Header().Set("Content-Length", strconv.Itoa(len(text)))
	w.WriteHeader(status)
	io.WriteString(w, text)
}

func serve(w http.ResponseWriter, r *http.Request) {
	path := r.URL.Path
	switch {
	case path == "/free":
		reply(w, 200, strconv.FormatInt(free.Load(), 10))
	case path == "/settle":
		debug.FreeOSMemory()
		reply(w, 200, "")
	case path == "/sum":
		sum(w, r)
	case strings.HasPrefix(path, "/bytes/"):
		size, _ := strconv.Atoi(path[7:])
		w.Header().Set("Content-Length", strconv.Itoa(size))
		piece := make([]byte, 16384)
		for at := 0; at < size; {
			part := piece[:min(len(piece), size-at)]
			for i := range part {
				part[i] = byte((at + i) % 251)
			}
			if _, err := w.Write(part); err != nil {
				return
			}
			at += len(part)
		}
	default:
		text := ""
		if _, query, found := strings.Cut(r.RequestURI, "?"); found {
			text = "?" + query
		}
		reply(w, 200, text)
	}
}

func main() {
	budget, err := strconv.ParseInt(os.Args[3], 10, 64)
	if err != nil {
		panic(err)
	}
	free.Store(budget)
	server := &http.Server{Addr: "127.0.0.1:" + os.Args[1], Handler: http.HandlerFunc(serve),
		ReadHeaderTimeout: brief, ReadTimeout: brief, WriteTimeout: brief, IdleTimeout: brief}
	done := make(chan error)
	go func() {
		io.Copy(io.Discard, os.Stdin)
		limit, cancel := context.WithTimeout(context.Background(), brief)
		defer cancel()
		done <- server.Shutdown(limit)
	}()
	if err := server.ListenAndServe(); err != http.ErrServerClosed {
		panic(err)
	}
	if err := <-done; err != nil {
		panic(err)
	}
	fmt.Println("stopped")
}
