// Each finding on net/http with default settings, without the kit.
// Prints one line per finding and exits 1 if Go no longer behaves this way.
package main

import (
	"bufio"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"time"
)

var failed bool

func report(name string, seen bool, detail string) {
	word := "seen"
	if !seen {
		word, failed = "NOT SEEN", true
	}
	fmt.Printf("%s  %s: %s\n", word, name, detail)
}

func open(handler http.HandlerFunc) (*httptest.Server, net.Conn) {
	s := httptest.NewServer(handler)
	peer, err := net.Dial("tcp", s.Listener.Addr().String())
	if err != nil {
		panic(err)
	}
	return s, peer
}

func main() {
	{
		// The handler answers after one byte and asks to close.
		_, peer := open(func(w http.ResponseWriter, r *http.Request) {
			io.ReadFull(r.Body, make([]byte, 1))
			w.Header().Set("Connection", "close")
		})
		io.WriteString(peer, "POST / HTTP/1.1\r\nHost: test\r\nContent-Length: 3\r\n\r\na")
		peer.SetReadDeadline(time.Now().Add(2 * time.Second))
		reader := bufio.NewReader(peer)
		reply, err := http.ReadResponse(reader, nil)
		if err != nil {
			panic(err)
		}
		_, err = reader.ReadByte()
		timeout, _ := err.(net.Error)
		held := timeout != nil && timeout.Timeout()
		report("an early reply with Connection: close leaves the connection open until the upload arrives",
			reply.Close && held, fmt.Sprintf("status %d, close announced %t, still open after 2 s %t", reply.StatusCode, reply.Close, held))
		peer.Close()
	}
	for _, partial := range []bool{false, true} {
		// One content byte. Then either nothing or part of the trailers.
		got := make(chan time.Time, 1)
		_, peer := open(func(w http.ResponseWriter, r *http.Request) {
			io.ReadFull(r.Body, make([]byte, 1))
			got <- time.Now()
		})
		request := "POST / HTTP/1.1\r\nHost: test\r\nTransfer-Encoding: chunked\r\n\r\n1\r\na\r\n"
		if partial {
			request += "0\r\nX-End: y"
		}
		io.WriteString(peer, request)
		arrived := true
		select {
		case <-got:
		case <-time.After(time.Second):
			arrived = false
		}
		if partial {
			report("a content byte waits for the end of the trailers", !arrived, fmt.Sprintf("handler got the byte within 1 s %t", arrived))
		} else if !arrived {
			panic("control failed, the byte did not arrive without trailers")
		}
		peer.Close()
	}
	if failed {
		os.Exit(1)
	}
}
