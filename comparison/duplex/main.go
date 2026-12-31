// Exercise the public /first duplex handler with Go's HTTP/1.1 transport.
package main

import (
	"context"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/httptrace"
	"net/textproto"
	"os"
	"strconv"
	"sync/atomic"
	"time"
)

func probe(port int, chunked bool) error {
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	base := "http://127.0.0.1:" + strconv.Itoa(port)
	// A transport can retry an idempotent GET on a fresh connection.
	// Refuse even a second dial and check the connection actually assigned.
	var dialed atomic.Bool
	transport := &http.Transport{
		DisableCompression:    true,
		ExpectContinueTimeout: 10 * time.Second,
		DialContext: func(ctx context.Context, network, address string) (net.Conn, error) {
			if dialed.Swap(true) {
				return nil, fmt.Errorf("second dial")
			}
			return (&net.Dialer{}).DialContext(ctx, network, address)
		},
	}
	defer transport.CloseIdleConnections()

	reader, writer := io.Pipe()
	defer writer.Close()
	// Bound pipe writes even if the transport stops reading the request.
	stop := context.AfterFunc(ctx, func() { reader.CloseWithError(ctx.Err()) })
	defer stop()
	post, err := http.NewRequestWithContext(ctx, "POST", base+"/first", reader)
	if err != nil {
		return fmt.Errorf("continue: %w", err)
	}
	post.Header.Set("Connection", "TE")
	post.Header.Set("TE", "trailers")
	post.Header.Set("Expect", "100-continue")
	want := "bend:0"
	if chunked {
		post.ContentLength = -1
		post.Trailer = http.Header{"X-End": {"yes"}}
		want = "bend:1"
	} else {
		post.ContentLength = 2
	}

	var original net.Conn
	first := make(chan error, 1)
	continued := false
	trace := &httptrace.ClientTrace{
		GotConn: func(info httptrace.GotConnInfo) { original = info.Conn },
		Got1xxResponse: func(code int, _ textproto.MIMEHeader) error {
			if code != 100 || continued {
				return fmt.Errorf("unexpected interim status %d", code)
			}
			continued = true
			fmt.Println("continue")
			// Never block the transport's response reader on the upload.
			go func() {
				_, err := writer.Write([]byte("a"))
				first <- err
			}()
			return nil
		},
	}
	res, err := transport.RoundTrip(post.WithContext(httptrace.WithClientTrace(ctx, trace)))
	if err != nil {
		return fmt.Errorf("continue/ack: %w", err)
	}
	defer res.Body.Close()
	if !continued || res.Proto != "HTTP/1.1" || res.StatusCode != 200 {
		return fmt.Errorf("ack: continue=%t, got %s %s", continued, res.Proto, res.Status)
	}
	if err := <-first; err != nil {
		return fmt.Errorf("ack: write a: %w", err)
	}
	var ack [1]byte
	if _, err := io.ReadFull(res.Body, ack[:]); err != nil || ack[0] != 'a' {
		return fmt.Errorf("ack: first byte %q, read error %v", ack, err)
	}
	fmt.Println("ack")
	if _, err := writer.Write([]byte("b")); err != nil {
		return fmt.Errorf("complete: write b: %w", err)
	}
	if err := writer.Close(); err != nil {
		return fmt.Errorf("complete: close upload: %w", err)
	}
	body, err := io.ReadAll(res.Body)
	if err != nil {
		return fmt.Errorf("complete: read: %w", err)
	}
	// RFC 9110 §6.5 allows trailer loss. Observe the next exchange only
	// after a complete response, keeping the application failure separate.
	missing := chunked && string(body) == "bend:0"
	if missing {
		fmt.Println("request-trailers:0")
	} else if string(body) != want {
		return fmt.Errorf("complete: remaining body %q, expected %q", body, want)
	}
	if values := res.Trailer.Values("X-Complete"); len(values) != 1 || values[0] != "yes" {
		return fmt.Errorf("complete: X-Complete trailer %q", values)
	}
	if missing {
		fmt.Println("response-trailer")
	} else {
		fmt.Println("complete")
	}

	reused := false
	nextTrace := &httptrace.ClientTrace{GotConn: func(info httptrace.GotConnInfo) {
		reused = info.Reused && info.Conn == original
	}}
	get, err := http.NewRequestWithContext(httptrace.WithClientTrace(ctx, nextTrace), "GET", base+"/next", nil)
	if err != nil {
		return fmt.Errorf("reused: %w", err)
	}
	next, err := transport.RoundTrip(get)
	if err != nil {
		return fmt.Errorf("reused: %w", err)
	}
	defer next.Body.Close()
	data, err := io.ReadAll(next.Body)
	if err != nil || !reused || next.Proto != "HTTP/1.1" || next.StatusCode != 204 || len(data) != 0 {
		return fmt.Errorf("reused: same=%t, got %s %s, body %q, read error %v", reused, next.Proto, next.Status, data, err)
	}
	fmt.Println("reused")
	if missing {
		return fmt.Errorf("complete: expected one request trailer, handler reported zero")
	}
	return nil
}

func main() {
	if len(os.Args) != 3 || (os.Args[2] != "fixed" && os.Args[2] != "chunked") {
		fmt.Fprintln(os.Stderr, "usage: duplex PORT fixed|chunked")
		os.Exit(2)
	}
	port, err := strconv.Atoi(os.Args[1])
	if err != nil || port < 1 || port > 65535 {
		fmt.Fprintln(os.Stderr, "invalid port")
		os.Exit(2)
	}
	if err := probe(port, os.Args[2] == "chunked"); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
