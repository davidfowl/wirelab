// Local comparison only. The direct servers do not call Go's HTTP library.
package main

import (
	"log"
	"net/http"
	"time"
)

func main() {
	s := &http.Server{
		Addr:              "127.0.0.1:18106",
		ReadHeaderTimeout: 5 * time.Second,
		Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			w.Header().Set("Content-Length", "3")
			w.Write([]byte("ok\n"))
		}),
	}
	log.Fatal(s.ListenAndServe())
}
