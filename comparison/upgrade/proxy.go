// Loopback-only comparison fixture using the Go standard library reverse proxy.
package main

import (
	"fmt"
	"log"
	"net/http"
	"net/http/httputil"
	"net/url"
	"os"
	"strconv"
)

func address(arg string) string {
	port, err := strconv.ParseUint(arg, 10, 16)
	if err != nil || port == 0 {
		log.Fatal("expected a nonzero TCP port")
	}
	return fmt.Sprintf("127.0.0.1:%d", port)
}

func main() {
	trace, err := os.Create(os.Args[3])
	if err != nil {
		log.Fatal(err)
	}
	target := &url.URL{Scheme: "http", Host: address(os.Args[2])}
	proxy := httputil.NewSingleHostReverseProxy(target)
	// Bypass environment proxy settings for this local comparison.
	proxy.Transport = &http.Transport{}
	proxy.ModifyResponse = func(res *http.Response) error {
		r := res.Request
		if _, err := fmt.Fprintln(trace, r.RemoteAddr, r.Method, r.URL.Path, res.StatusCode); err != nil {
			return err
		}
		return nil
	}
	log.Fatal(http.ListenAndServe(address(os.Args[1]), proxy))
}
