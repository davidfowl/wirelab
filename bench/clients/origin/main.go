// A fixed origin for the client comparison. It answers from prepared bytes and does the same for every client.
package main

import (
	"bufio"
	"bytes"
	"fmt"
	"io"
	"net"
	"os"
	"strconv"
	"strings"
	"sync/atomic"
	"time"
)

var replies = map[string][]byte{
	"/small": sized(13),
	"/large": sized(65536),
	"/trailer": []byte("HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nTransfer-Encoding: chunked\r\nTrailer: X-Sum\r\n\r\n" +
		strings.Repeat("10\r\n0123456789abcdef\r\n", 3) + "0\r\nX-Sum: 48\r\n\r\n"),
}

func sized(n int) []byte {
	head := fmt.Sprintf("HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: %d\r\n\r\n", n)
	return append([]byte(head), bytes.Repeat([]byte("x"), n)...)
}

func serve(peer net.Conn, delay time.Duration) {
	defer peer.Close()
	input := bufio.NewReader(peer)
	for {
		line, err := input.ReadString('\n')
		if err != nil {
			return
		}
		method, rest, _ := strings.Cut(line, " ")
		path, _, _ := strings.Cut(rest, " ")
		size := 0
		for {
			field, err := input.ReadString('\n')
			if err != nil {
				return
			}
			if field == "\r\n" {
				break
			}
			if name, value, _ := strings.Cut(field, ":"); strings.EqualFold(name, "Content-Length") {
				fmt.Sscan(value, &size)
			}
		}
		reply := replies[path]
		if want := map[string]int{"POST": 13}[method]; reply == nil || size != want {
			fmt.Printf("bad request: %q %d\n", line, size)
			return
		}
		if _, err := input.Discard(size); err != nil && err != io.EOF {
			return
		}
		time.Sleep(delay)
		if _, err := peer.Write(reply); err != nil {
			return
		}
	}
}

func main() {
	var delay time.Duration
	if len(os.Args) > 1 { // Milliseconds before each reply.
		number, err := strconv.Atoi(os.Args[1])
		if err != nil {
			panic(err)
		}
		delay = time.Duration(number) * time.Millisecond
	}
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		panic(err)
	}
	fmt.Println(listener.Addr().(*net.TCPAddr).Port)
	var accepted atomic.Int64
	go func() { // Each input line asks for the number of connections so far.
		for input := bufio.NewScanner(os.Stdin); input.Scan(); {
			fmt.Println(accepted.Load())
		}
	}()
	for {
		peer, err := listener.Accept()
		if err != nil {
			panic(err)
		}
		accepted.Add(1)
		go serve(peer, delay)
	}
}
