package main

import (
	"bufio"
	"bytes"
	"fmt"
	"io"
	"net"
	"testing"
	"time"
)

func TestFreshness(t *testing.T) {
	for _, mode := range []string{"fixed", "chunked"} {
		ops, err := prepare("8010", mode, 65536, 32)
		if err != nil {
			t.Fatal(err)
		}
		for i, op := range ops {
			if len(op.want) != 65536 || op.want[0] != byte(i) || !bytes.Equal(op.put, upload("8010", op.want, mode == "chunked")) {
				t.Fatal("wrong upload or tag", i)
			}
		}
		if _, err := prepare("8010", mode, 65536, 81); err == nil {
			t.Fatal("accepted out-of-model sequence")
		}
	}
}

// Both exchanges use this one connection. Force a stale same-length
// reply, including the case where just the last byte is stale.
func TestReadBack(t *testing.T) {
	ops, err := prepare("8010", "chunked", 65536, 2)
	if err != nil {
		t.Fatal(err)
	}
	req := get("8010", 1, false)
	for _, tc := range []string{"exact", "old", "suffix"} {
		t.Run(tc, func(t *testing.T) {
			client, server := net.Pipe()
			defer server.Close()
			defer client.Close()
			server.SetDeadline(time.Now().Add(3 * time.Second))
			answer := bytes.Clone(ops[2].want)
			if tc == "old" {
				answer = ops[1].want
			}
			if tc == "suffix" {
				answer[len(answer)-1] = ops[1].want[len(answer)-1]
			}
			done := make(chan error, 1)
			go func() {
				for i, want := range [][]byte{ops[2].put, req} {
					got := make([]byte, len(want))
					if _, err := io.ReadFull(server, got); err != nil || !bytes.Equal(got, want) {
						done <- fmt.Errorf("wrong request %d: %v", i, err)
						return
					}
					head := "HTTP/1.1 204 No Content\r\n\r\n"
					if i == 1 {
						head = "HTTP/1.1 200 OK\r\nContent-Length: 65536\r\n\r\n"
					}
					if _, err := io.WriteString(server, head); err != nil {
						done <- err
						return
					}
				}
				_, err := server.Write(answer)
				done <- err
			}()
			c := &connection{client, bufio.NewReaderSize(client, 65536)}
			got, err := perform("8010", c, req, ops[2])
			if (tc == "exact") != (err == nil) {
				t.Fatalf("unexpected result %v", err)
			}
			if err == nil && (got.Dial != 0 || got.Put <= 0 || got.Get <= 0 || got.Total != got.Put+got.Get) {
				t.Fatal(got)
			}
			if err := <-done; err != nil {
				t.Fatal(err)
			}
		})
	}
}
