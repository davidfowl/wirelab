// A Go net/http server for `vigil drive` to talk to. Standard library only.
//
//	go run . PORT [HANDLER_DELAY_MS] [IDLE_TIMEOUT_MS]
package main

import (
	"fmt"
	"net/http"
	"os"
	"strconv"
	"time"
)

func main() {
	delay, idle := 0, 0
	if len(os.Args) > 2 {
		delay, _ = strconv.Atoi(os.Args[2])
	}
	if len(os.Args) > 3 {
		idle, _ = strconv.Atoi(os.Args[3])
	}
	mux := http.NewServeMux()
	mux.HandleFunc("/", func(w http.ResponseWriter, r *http.Request) {
		time.Sleep(time.Duration(delay) * time.Millisecond)
		fmt.Fprint(w, "Hello World!")
	})
	srv := &http.Server{Addr: "127.0.0.1:" + os.Args[1], Handler: mux, IdleTimeout: time.Duration(idle) * time.Millisecond}
	srv.ListenAndServe()
}
