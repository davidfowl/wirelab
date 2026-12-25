// Go's reverse proxy with its default connection pool. Arguments: listen address, origin.
package main

import (
	"log"
	"net/http"
	"net/http/httputil"
	"net/url"
	"os"
)

func main() {
	origin, err := url.Parse("http://" + os.Args[2])
	if err != nil {
		log.Fatal(err)
	}
	proxy := &httputil.ReverseProxy{Rewrite: func(r *httputil.ProxyRequest) {
		r.SetURL(origin)
		r.Out.Header.Set("X-Proxied", "1")
	}}
	log.Fatal(http.ListenAndServe(os.Args[1], proxy))
}
