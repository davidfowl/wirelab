// Drive a single store key. Each PUT and its following GET share one socket.
package main

import (
	"bufio"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"os"
	"strconv"
	"time"
)

const timeout = 20 * time.Second

type operation struct {
	put, want []byte
}

func prepare(port, mode string, size, count int) ([]operation, error) {
	if count < 1 || count > 80 {
		return nil, fmt.Errorf("count out of range")
	}
	ops := make([]operation, count+1) // first pair warms the server
	switch mode {
	case "fixed", "chunked":
		if size != 65536 && size != 1048576 && size != 16777216 {
			return nil, fmt.Errorf("unexpected body size")
		}
		if int64(size)*int64(count+1) > 64<<20 {
			return nil, fmt.Errorf("fixture too large")
		}
		for seq := range ops {
			// The first byte is the operation number (Fresh.lean). Vary
			// the rest too, so a stale suffix cannot satisfy equality.
			body := make([]byte, size)
			for i := range body {
				body[i] = byte(seq + i + i/256 + i/65536)
			}
			ops[seq] = operation{upload(port, body, mode == "chunked"), body}
		}
	case "short", "fields", "churn":
		if size != 0 {
			return nil, fmt.Errorf("unexpected upload")
		}
		for i := range ops {
			ops[i].want = []byte{0, 1, 2}
		}
	default:
		return nil, fmt.Errorf("unknown case")
	}
	return ops, nil
}

type connection struct {
	net.Conn
	reader *bufio.Reader
}

func connect(port string) (*connection, error) {
	c, err := net.DialTimeout("tcp4", "127.0.0.1:"+port, timeout)
	if err != nil {
		return nil, err
	}
	return &connection{c, bufio.NewReaderSize(c, 65536)}, nil
}

func (c *connection) exchange(req []byte, status int, body []byte, close bool) error {
	if err := c.SetDeadline(time.Now().Add(timeout)); err != nil {
		return err
	}
	n, err := c.Write(req)
	if err != nil {
		return err
	}
	if n != len(req) {
		return io.ErrShortWrite
	}
	return check(c.reader, status, body, close)
}

type sample struct {
	Dial  int64 `json:"dial"`
	Put   int64 `json:"put"`
	Get   int64 `json:"get"`
	Total int64 `json:"total"`
}

func perform(port string, c *connection, req []byte, op operation) (sample, error) {
	var result sample
	begin := time.Now()
	churn := c == nil
	if churn {
		var err error
		c, err = connect(port)
		if err != nil {
			return result, fmt.Errorf("connect: %w", err)
		}
		defer c.Close()
		result.Dial = time.Since(begin).Nanoseconds()
	}
	if op.put != nil {
		if err := c.exchange(op.put, 204, nil, false); err != nil {
			return result, fmt.Errorf("PUT: %w", err)
		}
		result.Put = time.Since(begin).Nanoseconds()
	}
	if err := c.exchange(req, 200, op.want, churn); err != nil {
		return result, fmt.Errorf("GET: %w", err)
	}
	result.Total = time.Since(begin).Nanoseconds()
	result.Get = result.Total - result.Dial - result.Put
	return result, nil
}

func run(args []string) error {
	if len(args) != 4 {
		return fmt.Errorf("usage: client PORT MODE BYTES COUNT")
	}
	port, mode := args[0], args[1]
	size, err := strconv.Atoi(args[2])
	if err != nil {
		return err
	}
	count, err := strconv.Atoi(args[3])
	if err != nil {
		return err
	}
	ops, err := prepare(port, mode, size, count)
	if err != nil {
		return err
	}
	fields := 1
	if mode == "fields" {
		fields = 50
	}
	if mode == "churn" {
		fields = 2
	}
	req := get(port, fields, mode == "churn")
	var c *connection
	if mode != "churn" {
		c, err = connect(port)
		if err != nil {
			return err
		}
		defer c.Close()
	}
	if _, err = perform(port, c, req, ops[0]); err != nil {
		return fmt.Errorf("warmup: %w", err)
	}
	samples := make([]sample, count)
	fmt.Println("ready")
	input := bufio.NewReader(os.Stdin)
	if line, err := input.ReadString('\n'); err != nil || line != "go\n" {
		return fmt.Errorf("missing go")
	}
	begin := time.Now()
	for i := range samples {
		samples[i], err = perform(port, c, req, ops[i+1])
		if err != nil {
			return fmt.Errorf("operation %d: %w", i+1, err)
		}
	}
	wall := time.Since(begin).Nanoseconds()
	fmt.Println("done")
	if err := json.NewEncoder(os.Stdout).Encode(struct {
		Wall    int64    `json:"wall_ns"`
		Samples []sample `json:"samples"`
	}{wall, samples}); err != nil {
		return err
	}
	if _, err := input.ReadByte(); err != io.EOF {
		return fmt.Errorf("expected EOF")
	}
	return nil
}

func main() {
	if err := run(os.Args[1:]); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
