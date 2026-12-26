// Loopback net/http comparison. With a limit, leave excess peers in the
// listen queue until a connection closes. The default uses net.Listener.
package main

import (
	"fmt"
	"io"
	"log"
	"net"
	"net/http"
	"os"
	"strconv"
)

type limitedListener struct {
	net.Listener
	active chan struct{}
}

func (l limitedListener) Accept() (net.Conn, error) {
	l.active <- struct{}{}
	c, err := l.Listener.Accept()
	if err != nil {
		<-l.active
	}
	return c, err
}

func main() {
	if len(os.Args) != 3 || (os.Args[2] != "0" && os.Args[2] != "8") {
		log.Fatal("usage: go-hello PORT 0|8")
	}
	port, err := strconv.ParseUint(os.Args[1], 10, 16)
	if err != nil || port == 0 {
		log.Fatal("invalid port")
	}
	listener, err := net.Listen("tcp4", fmt.Sprintf("127.0.0.1:%d", port))
	if err != nil {
		log.Fatal(err)
	}

	mux := http.NewServeMux()
	mux.HandleFunc("GET /{$}", func(w http.ResponseWriter, r *http.Request) {
		const body = "Hello World!"
		w.Header().Set("Content-Length", strconv.Itoa(len(body)))
		io.WriteString(w, body)
	})
	server := &http.Server{Handler: mux, Protocols: new(http.Protocols)}
	server.Protocols.SetHTTP1(true)
	if os.Args[2] == "8" {
		active := make(chan struct{}, 8)
		listener = limitedListener{listener, active}
		server.ConnState = func(_ net.Conn, state http.ConnState) {
			if state == http.StateClosed || state == http.StateHijacked {
				<-active
			}
		}
	}
	log.Fatal(server.Serve(listener))
}
