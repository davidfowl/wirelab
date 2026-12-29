// The origin of comparison/proxies on Go's own server. Argument: port.
// It answers like csharp/Program.cs, without the paths that fail.
package main

import (
	"fmt"
	"io"
	"log"
	"net/http"
	"os"
	"strings"
	"sync"
)

func main() {
	var lock sync.Mutex
	var seen strings.Builder
	log.Fatal(http.ListenAndServe("127.0.0.1:"+os.Args[1], http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/log" {
			lock.Lock()
			defer lock.Unlock()
			io.WriteString(w, seen.String())
			seen.Reset()
			return
		}
		body, err := io.ReadAll(r.Body)
		if err != nil {
			return
		}
		sum := uint32(0)
		for _, b := range body {
			sum = sum*31 + uint32(b)
		}
		note := r.Trailer.Get("X-Note")
		if note == "" {
			note = "-"
		}
		marks := len(r.Header.Values("X-Proxied"))
		for _, value := range r.Header.Values("X-Forwarded-For") {
			if value == "192.0.2.7" {
				marks++
			}
		}
		line := fmt.Sprintf("%s %s %d %d %s", r.Method, r.RequestURI, len(body), sum, note)
		lock.Lock()
		if marks == 1 {
			seen.WriteString(line + " proxied\n")
		} else {
			seen.WriteString(line + " own\n")
		}
		lock.Unlock()
		switch r.URL.Path {
		case "/none":
			w.WriteHeader(204)
		case "/large":
			w.Header().Set("Content-Length", "300000")
			io.WriteString(w, strings.Repeat("l", 300000))
		case "/stream":
			for range 30 {
				io.WriteString(w, strings.Repeat("s", 10000))
			}
		default:
			io.WriteString(w, line)
		}
	})))
}
