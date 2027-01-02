// Keep many connections open and send GETs over them from a fixed number of senders.
// Usage: scale <port> <path> <size> <connections> <senders> <warmup> <requests> [header lines]
// After the warmup it prints "ready", waits for a line on stdin, then measures.
// With SCALE_HISTOGRAM set it adds a line of MICROSECONDS:REPLIES, rounded down to two digits. Then it keeps
// its connections until stdin ends, so that the caller can look at both processes first.
package main

import (
	"bufio"
	"fmt"
	"io"
	"net"
	"os"
	"sort"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"time"
)

type conn struct {
	peer   net.Conn
	reader *bufio.Reader
}

var dials atomic.Int64

func must(err error) {
	if err != nil {
		panic(err)
	}
}

func dial(port string) *conn {
	peer, err := net.DialTimeout("tcp", "127.0.0.1:"+port, 20*time.Second)
	must(err)
	dials.Add(1)
	return &conn{peer, bufio.NewReaderSize(peer, 64<<10)}
}

// Check the status, the length and every byte. Return whether the server keeps the connection.
func exchange(c *conn, request, want, buffer []byte) bool {
	must(c.peer.SetDeadline(time.Now().Add(20 * time.Second)))
	_, err := c.peer.Write(request)
	must(err)
	line, err := c.reader.ReadString('\n')
	must(err)
	if !strings.HasPrefix(line, "HTTP/1.1 200 ") {
		panic("unexpected status " + line)
	}
	size, keep := -1, true
	for {
		line, err = c.reader.ReadString('\n')
		must(err)
		if line == "\r\n" {
			break
		}
		name, value, _ := strings.Cut(strings.TrimSpace(line), ":")
		switch strings.ToLower(name) {
		case "content-length":
			size, err = strconv.Atoi(strings.TrimSpace(value))
			must(err)
		case "connection":
			keep = !strings.EqualFold(strings.TrimSpace(value), "close")
		case "transfer-encoding":
			panic("unexpected transfer coding")
		}
	}
	if size != len(want) {
		panic(fmt.Sprintf("length %d, expected %d", size, len(want)))
	}
	for at := 0; at < size; {
		n, err := io.ReadFull(c.reader, buffer[:min(len(buffer), size-at)])
		must(err)
		if string(buffer[:n]) != string(want[at:at+n]) {
			panic("the body differs")
		}
		at += n
	}
	return keep
}

func run(port string, idle chan *conn, senders, requests int, request, want []byte) []int64 {
	var left atomic.Int64
	left.Store(int64(requests))
	samples := make([][]int64, senders)
	var all sync.WaitGroup
	for i := range senders {
		all.Add(1)
		go func() {
			defer all.Done()
			buffer := make([]byte, 64<<10)
			for left.Add(-1) >= 0 {
				// The connection that has rested longest is next. A new one takes the place of one the server ends.
				c := <-idle
				start := time.Now()
				keep := exchange(c, request, want, buffer)
				samples[i] = append(samples[i], time.Since(start).Nanoseconds())
				if !keep {
					must(c.peer.Close())
					c = dial(port)
				}
				idle <- c
			}
		}()
	}
	all.Wait()
	var times []int64
	for _, s := range samples {
		times = append(times, s...)
	}
	return times
}

func main() {
	number := func(i int) int { n, err := strconv.Atoi(os.Args[i]); must(err); return n }
	port, size, connections, senders := os.Args[1], number(3), number(4), number(5)
	want := make([]byte, size)
	for i := range want {
		want[i] = byte(i)
	}
	request := []byte("GET " + os.Args[2] + " HTTP/1.1\r\nHost: 127.0.0.1:" + port + "\r\n" + strings.Join(os.Args[8:], "") + "\r\n")
	idle := make(chan *conn, connections)
	for range connections {
		idle <- dial(port)
	}
	run(port, idle, senders, number(6), request, want)
	fmt.Println("ready")
	_, err := bufio.NewReader(os.Stdin).ReadString('\n')
	must(err)
	dials.Store(0)
	start := time.Now()
	times := run(port, idle, senders, number(7), request, want)
	wall := time.Since(start).Nanoseconds()
	sort.Slice(times, func(a, b int) bool { return times[a] < times[b] })
	at := func(p float64) float64 { return float64(times[int(p*float64(len(times)-1))]) / 1000 }
	if os.Getenv("SCALE_HISTOGRAM") != "" {
		defer func() {
			fmt.Println(histogram(times))
			_, err := io.Copy(io.Discard, os.Stdin)
			must(err)
			// Go may collect, and so close, connections that nobody uses again. Closing them here is a use.
			for range connections {
				must((<-idle).peer.Close())
			}
		}()
	}
	fmt.Printf("%d,%d,%.1f,%.1f,%d\n", len(times), wall, at(.5), at(.99), dials.Load())
}

// The times are sorted, so equal buckets are neighbours.
func histogram(times []int64) string {
	var line strings.Builder
	for i := 0; i < len(times); {
		step := int64(1)
		for times[i]/1000/step >= 100 {
			step *= 10
		}
		low, first := times[i]/1000/step*step, i
		for i < len(times) && times[i]/1000/step*step == low {
			i++
		}
		fmt.Fprintf(&line, "%d:%d ", low, i-first)
	}
	return line.String()
}
