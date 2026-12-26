package main

import (
	"bufio"
	"io"
	"net"
	"strings"
	"testing"
	"time"
)

const ok = "HTTP/1.1 200 OK\r\nContent-Length: 3\r\n\r\n\x00\x01\x02"

func TestReply(t *testing.T) {
	if err := reply(bufio.NewReader(strings.NewReader(ok))); err != nil {
		t.Fatal(err)
	}
	for _, bad := range []string{
		"", ok[:len(ok)-1], ok + "!", strings.Replace(ok, "200", "204", 1),
		strings.Replace(ok, "1.1", "1.0", 1), strings.Replace(ok, "3", "4", 1),
		strings.Replace(ok, "\x01", "\x02", 1),
		strings.Replace(ok, "Content-Length: 3\r\n", "", 1),
		strings.Replace(ok, "OK\r\n", "OK\r\nContent-Length: 3\r\n", 1),
		strings.Replace(ok, "OK\r\n", "OK\r\nTransfer-Encoding: chunked\r\n", 1),
		strings.Replace(ok, "OK\r\n", "OK\r\nConnection: x, Close\r\n", 1),
	} {
		if reply(bufio.NewReader(strings.NewReader(bad))) == nil {
			t.Errorf("accepted %q", bad)
		}
	}
}

func pipes(t *testing.T, n int) ([]peer, []net.Conn) {
	clients := make([]peer, n)
	servers := make([]net.Conn, n)
	for i := range n {
		c, s := net.Pipe()
		t.Cleanup(func() { c.Close(); s.Close() })
		s.SetDeadline(time.Now().Add(3 * time.Second))
		clients[i] = peer{c, bufio.NewReader(c)}
		servers[i] = s
	}
	return clients, servers
}

func TestBarrier(t *testing.T) {
	const waves = 4
	clients, servers := pipes(t, 3)
	request := []byte("GET /stored-body HTTP/1.1\r\nHost: localhost\r\n\r\n")
	done := make(chan error, 1)
	go func() {
		for range waves {
			// No peer gets a reply until every peer has sent this wave.
			for _, s := range servers {
				got := make([]byte, len(request))
				if _, err := io.ReadFull(s, got); err != nil {
					done <- err
					return
				}
				if string(got) != string(request) {
					t.Error("wrong request")
				}
			}
			for i := len(servers) - 1; i >= 0; i-- {
				if _, err := io.WriteString(servers[i], ok); err != nil {
					done <- err
					return
				}
			}
		}
		done <- nil
	}()
	data, err := measure(clients, request, waves)
	if err != nil {
		t.Fatal(err)
	}
	if err := <-done; err != nil {
		t.Fatal(err)
	}
	if len(data.Waves) != waves || len(data.Released) != waves {
		t.Fatal("missing wave")
	}
	for i, wave := range data.Waves {
		if len(wave) != len(clients) {
			t.Fatal("missing peer")
		}
		limit := data.Wall
		if i+1 < waves {
			limit = data.Released[i+1]
		}
		for _, v := range wave {
			if data.Released[i] > v[0] || v[0] > v[1] || v[1] > v[2] || v[2] > limit {
				t.Fatalf("bad order in wave %d: %v", i, v)
			}
		}
	}
}

func TestNoRetry(t *testing.T) {
	clients, servers := pipes(t, 1)
	go func() {
		for _, body := range []string{ok, ok[:len(ok)-1]} {
			if _, err := io.ReadFull(servers[0], make([]byte, 1)); err != nil {
				return
			}
			if _, err := io.WriteString(servers[0], body); err != nil {
				return
			}
		}
		servers[0].Close()
	}()
	data, err := measure(clients, []byte("x"), 3)
	if err == nil || !strings.Contains(err.Error(), "wave 2 peer 1") || len(data.Waves) != 0 {
		t.Fatalf("got %v %v", data, err)
	}
}

func TestControl(t *testing.T) {
	input := bufio.NewReader(strings.NewReader("go\n"))
	if control(input, "go\n") != nil || control(input, "") != nil {
		t.Fatal("expected go then EOF")
	}
	for _, bad := range []string{"go", "ok\n", ""} {
		if control(bufio.NewReader(strings.NewReader(bad)), "go\n") == nil {
			t.Errorf("accepted %q", bad)
		}
	}
}
