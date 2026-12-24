// Minimal application. The standard library handles all HTTP framing.
package main

import (
	"bytes"
	"io"
	"log"
	"net/http"
	"os"
	"sync"
	"time"
)

func main() {
	var items sync.Map
	mux := http.NewServeMux()
	mux.HandleFunc("GET /control/links", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("X-Label", "  red:blue  ")
		w.Header().Add("Link", "</a>; rel=first; title=\"a,b\"")
		w.Header().Add("Link", "</b>; rel=last; title=\"c:d\"")
		io.WriteString(w, "abc")
	})
	mux.HandleFunc("GET /control/reset", func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusResetContent)
	})
	mux.HandleFunc("PUT /{key}", func(w http.ResponseWriter, r *http.Request) {
		data, err := io.ReadAll(r.Body)
		if err != nil {
			w.WriteHeader(http.StatusBadRequest)
			return
		}
		if r.Trailer.Get("X-Note") == "end" {
			w.Header().Set("X-Observed-Note", "yes")
		}
		if _, replaced := items.Swap(r.PathValue("key"), data); replaced {
			w.WriteHeader(http.StatusNoContent)
			return
		}
		w.WriteHeader(http.StatusCreated)
	})
	mux.HandleFunc("GET /{key}", func(w http.ResponseWriter, r *http.Request) {
		data, ok := items.Load(r.PathValue("key"))
		if !ok {
			http.NotFound(w, r)
			return
		}
		http.ServeContent(w, r, "", time.Time{}, bytes.NewReader(data.([]byte)))
	})
	log.Fatal(http.ListenAndServe("127.0.0.1:"+os.Args[1], mux))
}
