// Compare the request line and Host without connecting to any destination.
package main

import (
	"bufio"
	"bytes"
	"fmt"
	"net/http"
	"runtime"
	"strings"
)

func main() {
	fmt.Println(runtime.Version())
	for _, c := range [][2]string{
		{"GET", "http://Origin.test:080/a%2Fb?q=%3F"},
		{"GET", "http://origin.test/"},
		{"HEAD", "http://[::1]:8081//a?x=?"},
		{"GET", "http://[v1.a]:65535/?"},
		{"OPTIONS", "http://origin.test"},
		{"OPTIONS", "http://origin.test/"},
	} {
		req, err := http.NewRequest(c[0], c[1], nil)
		if err != nil && c[1] == "http://[v1.a]:65535/?" {
			fmt.Printf("%s %s -> NewRequest rejected (%v)\n", c[0], c[1], err)
			continue
		}
		if err != nil {
			panic(err)
		}
		var buf bytes.Buffer
		if err := req.WriteProxy(&buf); err != nil {
			panic(err)
		}
		lines := strings.Split(buf.String(), "\r\n")
		fmt.Printf("%s %s -> %s | %s\n", c[0], c[1], lines[0], lines[1])
		// Cross-check whether Go's independent receiver preserves the distinction.
		line := c[0] + " " + c[1] + " HTTP/1.1"
		raw := line + "\r\nHost: " + req.Host + "\r\n\r\n"
		parsed, err := http.ReadRequest(bufio.NewReader(strings.NewReader(raw)))
		if err != nil {
			panic(err)
		}
		if parsed.RequestURI != c[1] || parsed.Host != req.Host {
			panic("read mismatch")
		}
		if lines[1] != "Host: "+req.Host {
			panic("unexpected Host")
		}
		if lines[0] != line && c[1] != "http://origin.test" {
			panic("unexpected target")
		}
		if c[0] == "OPTIONS" {
			fmt.Printf("ReadRequest on input path %q\n", parsed.URL.Path)
		}
	}
}
