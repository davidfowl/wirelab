// client PORT CONNECTIONS WAVES [WARMERS]. Keep one goroutine per warmed socket.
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
	origin   time.Time
	Gap      []int64    `json:"gap_ns,omitempty"`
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
	data.origin = origin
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

// Warm each index once. A failing worker stops new assignments and we
// join the in-flight dials before closing any sockets.
func warm(n, limit int, one func(int) error) error {
	var group sync.WaitGroup
	var mu sync.Mutex
	var next int
	var failure error
	worker := func() {
		for {
			mu.Lock()
			if next == n || failure != nil {
				mu.Unlock()
				return
			}
			i := next
			next++
			mu.Unlock()
			if err := one(i); err != nil {
				mu.Lock()
				if failure == nil {
					failure = fmt.Errorf("warm peer %d: %w", i+1, err)
				}
				mu.Unlock()
				return
			}
		}
	}
	for range min(limit, n) - 1 {
		group.Go(worker)
	}
	worker()
	group.Wait()
	return failure
}

// The clocks have different origins but use the same monotonic timebase.
// Keep index order even when connections warm in a different order.
func (data *result) gaps(start time.Time, checked []int64) {
	offset := data.origin.Sub(start).Nanoseconds()
	data.Gap = make([]int64, len(checked))
	for i, finish := range checked {
		data.Gap[i] = offset + data.Waves[0][i][0] - finish
	}
}

func run(args []string, in io.Reader, out io.Writer) error {
	if len(args) != 3 && len(args) != 4 {
		return fmt.Errorf("usage: client PORT CONNECTIONS WAVES [WARMERS]")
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
	limit := 1
	var checked []int64
	if len(args) == 4 {
		limit, err = strconv.Atoi(args[3])
		if err != nil || limit < 1 || limit > 64 {
			return fmt.Errorf("warmers must be in 1..64")
		}
		checked = make([]int64, n)
	}
	peers := make([]peer, n)
	defer func() {
		for _, p := range peers {
			if p.Conn != nil {
				p.Close()
			}
		}
	}()
	start := time.Now()
	dialer := net.Dialer{Deadline: start.Add(timeout)}
	err = warm(n, limit, func(i int) error {
		conn, err := dialer.Dial("tcp4", address)
		if err != nil {
			return err
		}
		peers[i] = peer{conn, bufio.NewReader(conn)}
		var sample timing
		if err := peers[i].exchange(request, start, dialer.Deadline, &sample); err != nil {
			return err
		}
		if checked != nil {
			checked[i] = sample[2]
		}
		return nil
	})
	if err != nil {
		return err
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
	if checked != nil {
		data.gaps(start, checked)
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
