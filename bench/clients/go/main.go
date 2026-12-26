// One connection through net/http. See ../README.md for the protocol with run.py.
package main

import (
	"bufio"
	"fmt"
	"io"
	"net/http"
	"os"
	"strconv"
	"strings"
)

func main() {
	url, name := "http://127.0.0.1:"+os.Args[1]+"/"+os.Args[2], os.Args[2]
	warm, _ := strconv.Atoi(os.Args[3])
	count, _ := strconv.Atoi(os.Args[4])
	size := map[string]int{"small": 13, "large": 65536, "trailer": 48, "post": 13}[name]
	method := "GET"
	if name == "post" {
		method, url = "POST", strings.TrimSuffix(url, "post")+"small"
	}
	client := &http.Client{Transport: &http.Transport{MaxConnsPerHost: 1, DisableCompression: true}}
	run := func(n int) {
		for range n {
			var body io.Reader
			if method == "POST" {
				body = strings.NewReader("hello, origin")
			}
			request, _ := http.NewRequest(method, url, body)
			reply, err := client.Do(request)
			if err != nil {
				panic(err)
			}
			data, err := io.ReadAll(reply.Body)
			reply.Body.Close()
			if err != nil || reply.StatusCode != 200 || len(data) != size || name == "trailer" && reply.Trailer.Get("X-Sum") != "48" {
				panic(fmt.Sprint("bad reply ", reply.StatusCode, len(data), err))
			}
		}
	}
	input := bufio.NewReader(os.Stdin)
	run(warm)
	fmt.Println("ready")
	input.ReadString('\n')
	run(count)
	fmt.Println("done")
	input.ReadString('\n')
}
