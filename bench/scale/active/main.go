// client PORT CONNECTIONS WAVES. Keep one goroutine per warmed socket.
// The parent samples the server at ready and done, then sends EOF to release.
package main

import (
	"bufio"
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"os"
	"strconv"
	"sync"
	"time"
)

const timeout = 20 * time.Second

type peer struct {
	net.Conn
	reader *bufio.Reader
}

type timing [3]int64 // write start, write return, checked reply

type result struct {
	Wall     int64      `json:"wall_ns"`
	Released []int64    `json:"released_ns"`
	Waves    [][]timing `json:"waves"`
}

// The comparison serves a fixed three-byte body. No replacement sockets.
func reply(r *bufio.Reader) error {
	status, err := r.ReadSlice('\n')
	if err != nil {
		return err
	}
	if !bytes.HasPrefix(status, []byte("HTTP/1.1 200 ")) || !bytes.HasSuffix(status, []byte("\r\n")) {
		return fmt.Errorf("unexpected status %q", status)
	}
	length := false
	for {
		line, err := r.ReadSlice('\n')
		if err != nil {
			return err
		}
		if bytes.Equal(line, []byte("\r\n")) {
			break
		}
		name, value, ok := bytes.Cut(line, []byte(":"))
		if !ok || len(name) == 0 || !bytes.HasSuffix(line, []byte("\r\n")) {
			return fmt.Errorf("invalid field %q", line)
		}
		switch {
		case bytes.EqualFold(name, []byte("Content-Length")):
			if length || string(bytes.TrimSpace(value)) != "3" {
				return fmt.Errorf("unexpected Content-Length")
			}
			length = true
		case bytes.EqualFold(name, []byte("Transfer-Encoding")):
			return fmt.Errorf("unexpected transfer coding")
		case bytes.EqualFold(name, []byte("Connection")):
			for token := range bytes.SplitSeq(value, []byte(",")) {
				if bytes.EqualFold(bytes.TrimSpace(token), []byte("close")) {
					return fmt.Errorf("announced close")
				}
			}
		}
	}
	if !length {
		return fmt.Errorf("missing Content-Length")
	}
	var body [3]byte
	if _, err := io.ReadFull(r, body[:]); err != nil {
		return err
	}
	if body != [3]byte{0, 1, 2} || r.Buffered() != 0 {
		return fmt.Errorf("unexpected payload")
	}
	return nil
}

func (p peer) exchange(request []byte, origin, deadline time.Time, t *timing) error {
	if err := p.SetDeadline(deadline); err != nil {
		return err
	}
	t[0] = time.Since(origin).Nanoseconds()
	n, err := p.Write(request)
	t[1] = time.Since(origin).Nanoseconds()
	if err != nil {
		return err
	}
	if n != len(request) {
		return io.ErrShortWrite
	}
	if err := reply(p.reader); err != nil {
		return err
	}
	t[2] = time.Since(origin).Nanoseconds()
	return nil
}

func measure(peers []peer, request []byte, waves int) (result, error) {
	data := result{Released: make([]int64, waves), Waves: make([][]timing, waves)}
	gates := make([]chan struct{}, waves)
	for w := range gates {
		gates[w] = make(chan struct{})
		data.Waves[w] = make([]timing, len(peers))
	}
	var origin, deadline time.Time
	var barrier sync.WaitGroup
	errors := make([]error, len(peers))
	stop := make(chan struct{})
	defer close(stop)
	barrier.Add(len(peers))
	for i, p := range peers {
		go func() {
			barrier.Done()
			for w, gate := range gates {
				select {
				case <-stop:
					return
				case <-gate:
					errors[i] = p.exchange(request, origin, deadline, &data.Waves[w][i])
					barrier.Done()
				}
			}
		}()
	}
	barrier.Wait()
	origin = time.Now()
	for w, gate := range gates {
		barrier.Add(len(peers))
		deadline = time.Now().Add(timeout)
		data.Released[w] = time.Since(origin).Nanoseconds()
		close(gate)
		barrier.Wait()
		for i, err := range errors {
			if err != nil {
				return result{}, fmt.Errorf("wave %d peer %d: %w", w+1, i+1, err)
			}
		}
	}
	data.Wall = time.Since(origin).Nanoseconds()
	return data, nil
}

func control(input *bufio.Reader, want string) error {
	ok := make(chan bool, 1)
	go func() {
		b, err := input.ReadSlice('\n')
		ok <- string(b) == want && ((want == "" && err == io.EOF) || (want != "" && err == nil))
	}()
	select {
	case valid := <-ok:
		if !valid {
			return fmt.Errorf("unexpected control input")
		}
		return nil
	case <-time.After(timeout):
		return fmt.Errorf("control timeout")
	}
}

func run(args []string, in io.Reader, out io.Writer) error {
	if len(args) != 3 {
		return fmt.Errorf("usage: client PORT CONNECTIONS WAVES")
	}
	port, err := strconv.ParseUint(args[0], 10, 16)
	if err != nil || port == 0 {
		return fmt.Errorf("invalid port")
	}
	n, err := strconv.Atoi(args[1])
	if err != nil || n < 1 {
		return fmt.Errorf("invalid connection count")
	}
	waves, err := strconv.Atoi(args[2])
	if err != nil || waves < 1 {
		return fmt.Errorf("invalid wave count")
	}

	address := "127.0.0.1:" + args[0]
	request := []byte("GET /stored-body HTTP/1.1\r\nHost: " + address + "\r\n\r\n")
	peers := make([]peer, 0, n)
	defer func() {
		for _, p := range peers {
			p.Close()
		}
	}()
	start := time.Now()
	dialer := net.Dialer{Deadline: start.Add(timeout)}
	for i := range n {
		conn, err := dialer.Dial("tcp4", address)
		if err != nil {
			return fmt.Errorf("dial peer %d: %w", i+1, err)
		}
		p := peer{conn, bufio.NewReader(conn)}
		peers = append(peers, p)
		if err := p.exchange(request, start, dialer.Deadline, &timing{}); err != nil {
			return fmt.Errorf("warm peer %d: %w", i+1, err)
		}
	}
	input := bufio.NewReader(in)
	if _, err := fmt.Fprintln(out, "ready"); err != nil {
		return err
	}
	if err := control(input, "go\n"); err != nil {
		return err
	}
	data, err := measure(peers, request, waves)
	if err != nil {
		return err
	}
	if _, err := fmt.Fprintln(out, "done"); err != nil {
		return err
	}
	if err := json.NewEncoder(out).Encode(data); err != nil {
		return err
	}
	return control(input, "")
}

func main() {
	if err := run(os.Args[1:], os.Stdin, os.Stdout); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
