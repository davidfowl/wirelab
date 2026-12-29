// A client for run.py on Go's crypto/tls.
package main

import (
	"bufio"
	"crypto/rsa"
	"crypto/tls"
	"crypto/x509"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"strconv"
	"time"
)

// Go takes a cut between two records for the end, because popular sites end that way
// (https://github.com/golang/go/blob/go1.27.5/src/crypto/tls/conn.go#L627-L632). So note
// whether the transport ended first.
type below struct {
	net.Conn
	ended bool
}

func (b *below) Read(p []byte) (int, error) {
	n, err := b.Conn.Read(p)
	if err == io.EOF {
		b.ended = true
	}
	return n, err
}

// Go takes RSA keys from 1024 bits (https://go.dev/pkg/crypto/rsa#hdr-Minimum_key_size).
func strong(state tls.ConnectionState) error {
	for _, chain := range state.VerifiedChains {
		weak := false
		for _, one := range chain {
			key, isRSA := one.PublicKey.(*rsa.PublicKey)
			weak = weak || isRSA && key.N.BitLen() < 2048
		}
		if !weak {
			return nil
		}
	}
	return errors.New("an RSA key of less than 2048 bits")
}

func get(port, host, roots, seconds string) string {
	pem, err := os.ReadFile(roots)
	if err != nil {
		panic(err)
	}
	pool := x509.NewCertPool()
	pool.AppendCertsFromPEM(pem)
	wait, _ := strconv.ParseFloat(seconds, 64)
	plain, err := net.Dial("tcp", "127.0.0.1:"+port)
	if err != nil {
		panic(err)
	}
	defer plain.Close()
	plain.SetDeadline(time.Now().Add(time.Duration(wait * float64(time.Second))))
	under := &below{Conn: plain}
	conn := tls.Client(under, &tls.Config{ServerName: host, RootCAs: pool, VerifyConnection: strong, NextProtos: []string{"http/1.1"},
		MinVersion: tls.VersionTLS12, CipherSuites: []uint16{
			tls.TLS_ECDHE_ECDSA_WITH_AES_128_GCM_SHA256, tls.TLS_ECDHE_ECDSA_WITH_AES_256_GCM_SHA384,
			tls.TLS_ECDHE_RSA_WITH_AES_128_GCM_SHA256, tls.TLS_ECDHE_RSA_WITH_AES_256_GCM_SHA384,
			tls.TLS_ECDHE_ECDSA_WITH_CHACHA20_POLY1305_SHA256, tls.TLS_ECDHE_RSA_WITH_CHACHA20_POLY1305_SHA256}})
	if err := conn.Handshake(); err != nil {
		fmt.Fprintln(os.Stderr, err)
		return "refused"
	}
	fmt.Fprintf(conn, "GET / HTTP/1.1\r\nHost: %s:%s\r\nConnection: close\r\n\r\n", host, port)
	reply, err := http.ReadResponse(bufio.NewReader(conn), nil)
	if err == nil {
		var n int64
		if n, err = io.Copy(io.Discard, reply.Body); err == nil && (reply.ContentLength >= 0 || !under.ended) {
			return fmt.Sprint("whole ", n)
		}
	}
	if err != nil && !errors.Is(err, io.ErrUnexpectedEOF) {
		fmt.Fprintln(os.Stderr, err)
	}
	return "cut"
}

func main() { fmt.Println(get(os.Args[1], os.Args[2], os.Args[3], os.Args[4])) }
