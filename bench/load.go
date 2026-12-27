// Closed-loop HTTP/1.1 load driver. Each lane owns exactly one socket at a time.
package main

import (
	"bufio"
	"bytes"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"sort"
	"strconv"
	"time"
)

func check(err error) {
	if err != nil {
		panic(err)
	}
}

// Require the same origin header work from every benchmark participant.
// Allow one second of cache age for heartbeat-based clocks.
func validDate(values []string, before, after time.Time) bool {
	if len(values) != 1 || len(values[0]) != 29 {
		return false
	}
	stamp, err := time.Parse(http.TimeFormat, values[0])
	return err == nil && stamp.Format(http.TimeFormat) == values[0] &&
		stamp.Unix() >= before.Unix()-1 && stamp.Unix() <= after.Unix()
}

// The request limit of the servers (#350).
const perConnection = 1000

func batch(port string, route string, rounds int, ready chan<- bool, start <-chan struct{}, done chan<- []int64) {
	request := []byte("GET /health HTTP/1.1\r\nHost: localhost\r\n\r\n")
	want := []byte("ok\n")
	if route == "headers" {
		request = append([]byte("GET /health HTTP/1.1\r\nHost: localhost\r\nX-Pad: "), bytes.Repeat([]byte{'a'}, 4096)...)
		request = append(request, []byte("\r\n\r\n")...)
	} else if route == "echo" {
		want = bytes.Repeat([]byte{0, 255, 10, 13}, 1024)
		request = append([]byte("POST /echo HTTP/1.1\r\nHost: localhost\r\nContent-Length: 4096\r\n\r\n"), want...)
	}
	samples := make([]int64, 0, rounds*100)
	ready <- true
	<-start
	var conn net.Conn
	var reader *bufio.Reader
	// A round is 100 requests. A connection carries as many as the servers allow.
	for i, j := 0, 0; i < rounds*100; i++ {
		before := time.Now()
		if j%perConnection == 0 {
			var err error
			conn, err = net.DialTimeout("tcp4", "127.0.0.1:"+port, 3*time.Second)
			check(err)
			reader, j = bufio.NewReader(conn), 0
		}
		j++
		check(conn.SetDeadline(before.Add(5 * time.Second)))
		_, err := conn.Write(request)
		check(err)
		r, err := http.ReadResponse(reader, nil)
		check(err)
		payload, err := io.ReadAll(io.LimitReader(r.Body, int64(len(want)+1)))
		check(err)
		if !validDate(r.Header.Values("Date"), before, time.Now()) {
			panic(fmt.Sprintf("request %d invalid Date %q", j, r.Header.Values("Date")))
		}
		if r.Proto != "HTTP/1.1" || r.StatusCode != 200 || r.Close != (j == perConnection) || !bytes.Equal(payload, want) {
			panic(fmt.Sprintf("request %d status %s close %v size %d", j, r.Status, r.Close, len(payload)))
		}
		check(r.Body.Close())
		samples = append(samples, time.Since(before).Nanoseconds())
		if j == perConnection || i == rounds*100-1 {
			check(conn.Close())
		}
	}
	done <- samples
}
func main() {
	port := os.Args[1]
	lanes, err := strconv.Atoi(os.Args[2])
	check(err)
	rounds, err := strconv.Atoi(os.Args[3])
	check(err)
	ready := make(chan bool)
	start := make(chan struct{})
	done := make(chan []int64)
	for i := 0; i < lanes; i++ {
		go batch(port, os.Args[4], rounds, ready, start, done)
	}
	for i := 0; i < lanes; i++ {
		<-ready
	}
	times := make([]int64, 0, lanes*rounds*100)
	t := time.Now()
	close(start)
	for i := 0; i < lanes; i++ {
		times = append(times, (<-done)...)
	}
	elapsed := time.Since(t).Seconds()
	sort.Slice(times, func(i, j int) bool { return times[i] < times[j] })
	us := func(p int) float64 { return float64(times[len(times)*p/100-1]) / 1000 }
	fmt.Printf("%d,%.6f,%.1f,%.1f,%.1f,%.1f\n", len(times), elapsed, float64(len(times))/elapsed, us(50), us(95), us(99))
}
