package main

import (
	"bufio"
	"bytes"
	"io"
	"strconv"
	"strings"
	"testing"
	"testing/iotest"
)

func TestGETFields(t *testing.T) {
	for _, tc := range []struct {
		fields int
		close  bool
	}{{1, false}, {50, false}, {2, true}} {
		data := string(get("8123", tc.fields, tc.close))
		lines := strings.Split(data, "\r\n")
		if len(lines) != tc.fields+3 || lines[0] != "GET /stored-body HTTP/1.1" ||
			lines[1] != "Host: 127.0.0.1:8123" || !strings.HasSuffix(data, "\r\n\r\n") ||
			strings.Contains(data, "\r\nConnection: close\r\n") != tc.close {
			t.Fatalf("wrong request %q", data)
		}
		for _, line := range lines[1 : len(lines)-2] {
			if !strings.Contains(line, ": ") || strings.IndexFunc(line, func(r rune) bool { return r < ' ' || r > '~' }) != -1 {
				t.Fatalf("unexpected field %q", line)
			}
		}
	}
}

func TestUploadBoundaries(t *testing.T) {
	const put = "PUT /stored-body HTTP/1.1\r\nHost: 127.0.0.1:8123\r\n"
	const header = put + "Transfer-Encoding: chunked\r\n\r\n"
	block := strings.Repeat("\x00\r\n\xff", 4096)
	chunk := "4000\r\n" + block + "\r\n"
	for _, tc := range []struct{ body, encoded string }{
		{"", ""}, {block, chunk}, {block + block + "abc", chunk + chunk + "3\r\nabc\r\n"},
	} {
		fixed := put + "Content-Length: " + strconv.Itoa(len(tc.body)) + "\r\n\r\n" + tc.body
		if string(upload("8123", []byte(tc.body), false)) != fixed {
			t.Error("incorrect fixed-length PUT")
		}
		if string(upload("8123", []byte(tc.body), true)) != header+tc.encoded+"0\r\n\r\n" {
			t.Error("incorrect chunked PUT")
		}
	}
}

func TestStoreReplies(t *testing.T) {
	const head = "HTTP/1.1 200 OK\r\nContent-Length: 3\r\n"
	const empty = "HTTP/1.1 204 No Content\r\n"
	const closeHead = head + "Connection: extra, ClOsE\r\n\r\n"
	for _, tc := range []struct {
		wire      string
		status    int
		body      string
		close, ok bool
	}{
		{head + "\r\nabc", 200, "abc", false, true},
		{empty + "\r\n", 204, "", false, true},
		{closeHead + "abc", 200, "abc", true, true},
		{closeHead + "abc!", 200, "abc", true, false},
		{closeHead + "abc", 200, "abc", false, false},
		{head + "\r\nabc", 200, "abc", true, false},
		{empty + "Content-Length: 0\r\n\r\n", 204, "", false, false},
		{empty + "\r\nx", 204, "", false, false},
		{empty + "\r\n", 200, "abc", false, false},
		{head + "\r\nab", 200, "abc", false, false},
		{head + "\r\nxyz", 200, "abc", false, false},
		{head + "Content-Length: 3\r\n\r\nabc", 200, "abc", false, false},
		{head + "Transfer-Encoding: chunked\r\n\r\nabc", 200, "abc", false, false},
		{"HTTP/1.1 200 OK\r\n\r\nabc", 200, "abc", false, false},
		{"HTTP/1.0 200 OK\r\nContent-Length: 3\r\n\r\nabc", 200, "abc", false, false},
	} {
		err := check(bufio.NewReader(strings.NewReader(tc.wire)), tc.status, []byte(tc.body), tc.close)
		if (err == nil) != tc.ok {
			t.Errorf("reply %q close=%v: %v", tc.wire, tc.close, err)
		}
	}
}

func TestLargeFragmentedReply(t *testing.T) {
	body := bytes.Repeat([]byte{0, 1, 2, 255}, 8192)
	wire := append([]byte("HTTP/1.1 200 OK\r\ncontent-length: 32768\r\n\r\n"), body...)
	read := func() error {
		r := bufio.NewReaderSize(iotest.OneByteReader(bytes.NewReader(wire)), 64)
		return check(r, 200, body, false)
	}
	if err := read(); err != nil {
		t.Fatal(err)
	}
	wire[len(wire)-1] ^= 1
	if read() == nil {
		t.Error("missed change in final byte")
	}
}

func TestCloseRequiresCleanEOF(t *testing.T) {
	const reply = "HTTP/1.1 200 OK\r\nContent-Length: 3\r\nConnection: close\r\n\r\nabc"
	r := io.MultiReader(strings.NewReader(reply), iotest.ErrReader(io.ErrUnexpectedEOF))
	if check(bufio.NewReader(r), 200, []byte("abc"), true) == nil {
		t.Error("accepted read failure instead of clean EOF")
	}
}
