// Comparison client only. The Python peer checks the exact request boundary.
package main

import (
	"fmt"
	"io"
	"net/http"
	"os"
	"strings"
	"time"
)

func must(err error) {
	if err != nil {
		panic(err)
	}
}

func main() {
	transport := &http.Transport{ExpectContinueTimeout: time.Minute, MaxConnsPerHost: 1}
	defer transport.CloseIdleConnections()
	c := &http.Client{Transport: transport, Timeout: 5 * time.Second}
	addr := "http://127.0.0.1:" + os.Args[1]
	post, err := http.NewRequest("POST", addr+"/first", strings.NewReader("abc"))
	must(err)
	post.Header.Set("Expect", "100-continue")
	res, err := c.Do(post)
	must(err)
	data, err := io.ReadAll(res.Body)
	must(err)
	must(res.Body.Close())
	if len(data) != 0 || res.Proto != "HTTP/1.1" {
		panic("unexpected response")
	}
	fmt.Println(res.StatusCode, res.Close)
	if res.Close {
		return
	}
	next, err := c.Get(addr + "/next")
	must(err)
	data, err = io.ReadAll(next.Body)
	must(err)
	must(next.Body.Close())
	if next.StatusCode != 200 || string(data) != "end" {
		panic("successor response")
	}
	fmt.Println(string(data))
}
