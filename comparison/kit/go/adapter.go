// Conformance kit adapter over net/http. The library owns all HTTP parsing,
// framing and persistence. Handlers only produce the profile's content.
package main

import (
	"bufio"
	"bytes"
	"context"
	"errors"
	"fmt"
	"io"
	"log"
	"net"
	"net/http"
	"os"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"time"
)

const bodySize = 16 << 20

func say(format string, args ...any) { fmt.Fprintf(os.Stdout, format+"\n", args...) }

func must(err error) {
	if err != nil {
		log.Fatal(err)
	}
}

// refuse is the adapter's reply to an upload the library could not finish.
func refuse(w http.ResponseWriter) {
	w.Header().Set("Content-Length", "0")
	w.WriteHeader(http.StatusBadRequest)
}

func offersTrailers(r *http.Request) bool {
	nominated := false
	for _, v := range strings.Split(strings.Join(r.Header.Values("Connection"), ","), ",") {
		nominated = nominated || strings.EqualFold(strings.TrimSpace(v), "TE")
	}
	return nominated && strings.EqualFold(r.Header.Get("TE"), "trailers")
}

// server covers the server, storage and stream profiles.
func server() http.Handler {
	mux := http.NewServeMux()
	write := func(w http.ResponseWriter, text string) {
		io.WriteString(w, text)
		http.NewResponseController(w).Flush()
	}
	mux.HandleFunc("GET /{$}", func(w http.ResponseWriter, r *http.Request) { io.WriteString(w, "Hello World!") })
	mux.HandleFunc("GET /ok", func(w http.ResponseWriter, r *http.Request) {})
	mux.HandleFunc("POST /echo", func(w http.ResponseWriter, r *http.Request) {
		data, err := io.ReadAll(r.Body)
		if err != nil {
			refuse(w)
			return
		}
		if r.Trailer.Get("X-Note") == "end" {
			w.Header().Set("X-Observed-Note", "yes")
		}
		w.Header().Set("Content-Length", strconv.Itoa(len(data)))
		w.Write(data)
	})
	stream := func(path, length string, run func(http.ResponseWriter)) {
		mux.HandleFunc("GET "+path, func(w http.ResponseWriter, r *http.Request) {
			if length != "" {
				w.Header().Set("Content-Length", length)
			}
			if r.Method != http.MethodHead {
				run(w)
			}
		})
	}
	pair := func(w http.ResponseWriter) { write(w, "a"); write(w, ""); write(w, "\r\n") }
	stream("/stream", "", pair)
	stream("/stream/fixed", "3", pair)
	stream("/stream/empty", "", func(w http.ResponseWriter) { write(w, "") })
	stream("/stream/short", "3", func(w http.ResponseWriter) { write(w, "a") })
	stream("/stream/over", "2", func(w http.ResponseWriter) { write(w, "a"); write(w, "bc"); write(w, "b") })
	stream("/stream/fail", "", func(w http.ResponseWriter) {
		write(w, "a")
		panic(http.ErrAbortHandler)
	})
	tail := func(path string, run func(http.ResponseWriter)) {
		mux.HandleFunc("GET "+path, func(w http.ResponseWriter, r *http.Request) {
			offered := offersTrailers(r)
			if offered {
				w.Header().Set("Trailer", "X-End")
			} else {
				w.Header().Set("Content-Length", "3")
			}
			run(w)
			if offered {
				w.Header().Set("X-End", "yes")
			}
		})
	}
	tail("/stream/tail", pair)
	tail("/stream/tail-short", func(w http.ResponseWriter) { write(w, "a") })
	return mux
}

// requestBody serves one connection and reports what the handler saw.
func requestBody(action string) {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /next", func(w http.ResponseWriter, r *http.Request) {
		say("next")
		w.Header().Set("Connection", "close")
		w.WriteHeader(http.StatusNoContent)
	})
	mux.HandleFunc("POST /{$}", func(w http.ResponseWriter, r *http.Request) {
		say("head")
		first := make([]byte, 1)
		if _, err := io.ReadFull(r.Body, first); err != nil || first[0] != 'a' {
			refuse(w)
			return
		}
		say("first")
		if action == "stop" {
			say("partial")
			w.Header().Set("Connection", "close")
			return
		}
		rest, err := io.ReadAll(r.Body)
		if err != nil || (action == "read" && string(rest) != "bc") {
			refuse(w)
			return
		}
		say("complete %d", len(r.Trailer))
	})
	listener, err := net.Listen("tcp4", "127.0.0.1:0")
	must(err)
	closed := make(chan struct{})
	var once sync.Once
	s := &http.Server{Handler: mux, ConnState: func(_ net.Conn, state http.ConnState) {
		if state == http.StateClosed {
			once.Do(func() { close(closed) })
		}
	}}
	say("%d", listener.Addr().(*net.TCPAddr).Port)
	go s.Serve(listener)
	<-closed
}

type host struct {
	probe    string
	release  chan struct{}
	body     time.Duration
	next     atomic.Int64
	handlers sync.WaitGroup
}

func (h *host) wait(r *http.Request) bool {
	select {
	case <-h.release:
		return true
	case <-r.Context().Done():
		return false
	}
}

func (h *host) handler() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /probe", func(w http.ResponseWriter, r *http.Request) { io.WriteString(w, h.probe) })
	mux.HandleFunc("GET /next", func(w http.ResponseWriter, r *http.Request) { h.next.Add(1) })
	mux.HandleFunc("GET /held", func(w http.ResponseWriter, r *http.Request) {
		say("entered")
		if h.wait(r) {
			io.WriteString(w, "done")
		}
	})
	mux.HandleFunc("GET /stream", func(w http.ResponseWriter, r *http.Request) {
		io.WriteString(w, "d")
		http.NewResponseController(w).Flush()
		if !h.wait(r) {
			panic(http.ErrAbortHandler)
		}
		io.WriteString(w, "one")
	})
	mux.HandleFunc("POST /echo", func(w http.ResponseWriter, r *http.Request) {
		data, err := io.ReadAll(r.Body)
		if err != nil {
			refuse(w)
			return
		}
		w.Write(data)
	})
	mux.HandleFunc("POST /pull", func(w http.ResponseWriter, r *http.Request) {
		if h.body > 0 {
			http.NewResponseController(w).SetReadDeadline(time.Now().Add(h.body))
		}
		first := make([]byte, 1)
		if _, err := io.ReadFull(r.Body, first); err != nil {
			say("failed")
			return
		}
		say("reading")
		if _, err := io.Copy(io.Discard, r.Body); err != nil {
			if _, again := r.Body.Read(first); again == nil {
				log.Print("a failed body read succeeded on retry")
			}
			say("failed")
		} else {
			say("complete %d", len(r.Trailer))
		}
		io.WriteString(w, "done")
	})
	write := func(w http.ResponseWriter, id, fill string) {
		w.Header().Set("Content-Length", strconv.Itoa(bodySize))
		say("writing")
		_, err := w.Write(bytes.Repeat([]byte(fill), bodySize))
		if id == "" {
			return
		}
		if err == nil {
			say("written %s", id)
		} else {
			say("interrupted %s", id)
		}
	}
	mux.HandleFunc("GET /write", func(w http.ResponseWriter, r *http.Request) { write(w, "", "w") })
	mux.HandleFunc("GET /write/{id}", func(w http.ResponseWriter, r *http.Request) {
		write(w, r.PathValue("id"), r.PathValue("id"))
	})
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		h.handlers.Add(1)
		defer h.handlers.Done()
		mux.ServeHTTP(w, r)
	})
}

func shutdown(port string, grace, body time.Duration) {
	input := bufio.NewScanner(os.Stdin)
	expect := func(allowed ...string) string {
		input.Scan()
		for _, word := range allowed {
			if input.Text() == word {
				return word
			}
		}
		log.Fatalf("unexpected control line %q", input.Text())
		return ""
	}
	for generation, probe := range []string{"ok", "new"} {
		h := &host{probe: probe, release: make(chan struct{}), body: body}
		s := &http.Server{Handler: h.handler()}
		// Shutdown runs these hooks after it closes the listener.
		admission := make(chan struct{})
		s.RegisterOnShutdown(func() { close(admission) })
		listener, err := net.Listen("tcp4", "127.0.0.1:"+port)
		must(err)
		go s.Serve(listener)
		say("ready")
		expect("stop")
		ctx, cancel := context.WithTimeout(context.Background(), grace)
		result := make(chan error, 1)
		go func() { result <- s.Shutdown(ctx) }()
		<-admission
		if generation == 0 {
			say("draining")
			if expect("release", "wait") == "release" {
				close(h.release)
			}
		}
		outcome := "Drained"
		if err := <-result; errors.Is(err, context.DeadlineExceeded) {
			outcome = "TimedOut"
			s.Close()
		} else {
			must(err)
		}
		h.handlers.Wait()
		cancel()
		say("stopped %s %d", outcome, h.next.Load())
		if generation == 0 {
			expect("restart")
		}
	}
}

func millis(text string) time.Duration {
	n, err := strconv.Atoi(text)
	must(err)
	return time.Duration(n) * time.Millisecond
}

func main() {
	args := os.Args[1:]
	switch args[0] {
	case "--request-body":
		requestBody(args[1])
	case "--shutdown":
		var body time.Duration
		if len(args) > 3 {
			body = millis(args[3])
		}
		shutdown(args[1], millis(args[2]), body)
	default:
		log.Fatal(http.ListenAndServe("127.0.0.1:"+args[0], server()))
	}
}
