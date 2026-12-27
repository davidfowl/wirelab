// Run beside an unchanged copy of bench/scale/main.go.
package main

import (
	"bufio"
	"bytes"
	"fmt"
	"io"
	"net"
	"testing"
)

func TestReply(t *testing.T) {
	payload := bytes.Repeat([]byte("ab"), 32768)
	for _, test := range []struct {
		name    string
		size    int
		corrupt bool
		failure string
	}{
		{"exact", len(payload), false, ""},
		{"last byte", len(payload), true, "the body differs"},
		{"length", len(payload) - 1, false, "length 65535, expected 65536"},
	} {
		t.Run(test.name, func(t *testing.T) {
			peer, origin := net.Pipe()
			defer peer.Close()
			defer origin.Close()
			request := []byte("GET /stored-body HTTP/1.1\r\nHost: test\r\n\r\n")
			body := bytes.Clone(payload)
			if test.corrupt {
				body[len(body)-1] ^= 1
			}
			go func() {
				if _, err := io.ReadFull(origin, make([]byte, len(request))); err != nil {
					return
				}
				fmt.Fprintf(origin, "HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n", test.size)
				origin.Write(body)
			}()
			defer func() {
				got := recover()
				if (got == nil && test.failure != "") || (got != nil && got != test.failure) {
					t.Fatalf("got %v, expected %q", got, test.failure)
				}
			}()
			if !exchange(&conn{peer, bufio.NewReader(peer)}, request, payload, make([]byte, 65536)) {
				t.Error("unexpected close")
			}
		})
	}
}
