package main

import (
	"bufio"
	"bytes"
	"fmt"
	"io"
	"strconv"
)

// Count Host and the optional Connection field in the requested total.
func get(port string, fields int, close bool) []byte {
	var out bytes.Buffer
	fmt.Fprintf(&out, "GET /stored-body HTTP/1.1\r\nHost: 127.0.0.1:%s\r\n", port)
	fields--
	if close {
		out.WriteString("Connection: close\r\n")
		fields--
	}
	if fields < 0 {
		panic("too few fields for GET")
	}
	for i := range fields {
		fmt.Fprintf(&out, "X-Field-%02d: value\r\n", i)
	}
	out.WriteString("\r\n")
	return out.Bytes()
}

func upload(port string, body []byte, chunked bool) []byte {
	var out bytes.Buffer
	fmt.Fprintf(&out, "PUT /stored-body HTTP/1.1\r\nHost: 127.0.0.1:%s\r\n", port)
	if !chunked {
		fmt.Fprintf(&out, "Content-Length: %d\r\n\r\n", len(body))
		out.Write(body)
		return out.Bytes()
	}
	out.WriteString("Transfer-Encoding: chunked\r\n\r\n")
	for len(body) > 0 {
		n := min(16<<10, len(body))
		fmt.Fprintf(&out, "%x\r\n", n)
		out.Write(body[:n])
		out.WriteString("\r\n")
		body = body[n:]
	}
	out.WriteString("0\r\n\r\n")
	return out.Bytes()
}

// The driver sends one request at a time and sets a socket deadline.
// A replacement PUT has no response body. GET uses one explicit length.
func check(reader *bufio.Reader, status int, body []byte, close bool) error {
	expected := "HTTP/1.1 200 "
	if status == 204 && len(body) == 0 {
		expected = "HTTP/1.1 204 "
	} else if status != 200 {
		return fmt.Errorf("unsupported response expectation")
	}
	line, err := reader.ReadSlice('\n')
	if err != nil {
		return err
	}
	if !bytes.HasPrefix(line, []byte(expected)) || !bytes.HasSuffix(line, []byte("\r\n")) {
		return fmt.Errorf("expected %d, got %q", status, line)
	}
	length, closing := false, false
	for {
		line, err = reader.ReadSlice('\n')
		if err != nil {
			return err
		}
		if bytes.Equal(line, []byte("\r\n")) {
			break
		}
		name, value, ok := bytes.Cut(line, []byte(":"))
		if !ok || len(name) == 0 || !bytes.HasSuffix(line, []byte("\r\n")) {
			return fmt.Errorf("invalid field")
		}
		switch {
		case bytes.EqualFold(name, []byte("Content-Length")):
			size, err := strconv.ParseUint(string(bytes.TrimSpace(value)), 10, 64)
			if err != nil || length || status == 204 || size != uint64(len(body)) {
				return fmt.Errorf("unexpected Content-Length")
			}
			length = true
		case bytes.EqualFold(name, []byte("Transfer-Encoding")):
			return fmt.Errorf("unexpected transfer coding")
		case bytes.EqualFold(name, []byte("Connection")):
			for token := range bytes.SplitSeq(value, []byte(",")) {
				if bytes.EqualFold(bytes.TrimSpace(token), []byte("close")) {
					closing = true
				}
			}
		}
	}
	if status == 200 && !length {
		return fmt.Errorf("missing Content-Length")
	}
	if close != closing {
		return fmt.Errorf("unexpected connection policy")
	}
	// Compare in the reader's buffer even for bodies larger than that buffer.
	for len(body) > 0 {
		n := min(len(body), reader.Size())
		got, err := reader.Peek(n)
		if err != nil {
			return err
		}
		if !bytes.Equal(got, body[:n]) {
			return fmt.Errorf("body differs")
		}
		if _, err := reader.Discard(n); err != nil {
			return err
		}
		body = body[n:]
	}
	if reader.Buffered() != 0 {
		return fmt.Errorf("extra response bytes")
	}
	if close {
		if _, err := reader.ReadByte(); err != io.EOF {
			return fmt.Errorf("expected EOF after reply, got %v", err)
		}
	}
	return nil
}
