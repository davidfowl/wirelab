// Replay valid response prefixes through Go's streaming HTTP/1.1 reader.
package main

import (
	"bufio"
	"bytes"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"os"
)

type input struct {
	Method string
	Prefix []byte
	Fin    bool
}

type result struct {
	Status   int
	Data     []byte
	Complete bool
}

// A complete framed response must finish while the origin is still open.
var waiting = errors.New("unexpected read beyond supplied response")

type hold struct{}

func (hold) Read([]byte) (int, error) { return 0, waiting }

func replay(in input) result {
	var source io.Reader = bytes.NewReader(in.Prefix)
	if !in.Fin {
		source = io.MultiReader(source, hold{})
	}
	reader := bufio.NewReader(source)
	req := &http.Request{Method: in.Method}
	for {
		response, err := http.ReadResponse(reader, req)
		if errors.Is(err, waiting) {
			panic(err)
		}
		if err != nil {
			return result{}
		}
		data, err := io.ReadAll(response.Body)
		response.Body.Close()
		if errors.Is(err, waiting) {
			panic(err)
		}
		if err == nil && response.StatusCode == 103 {
			continue
		}
		return result{response.StatusCode, data, err == nil}
	}
}

func main() {
	dec := json.NewDecoder(os.Stdin)
	enc := json.NewEncoder(os.Stdout)
	for {
		var in input
		if err := dec.Decode(&in); err == io.EOF {
			return
		} else if err != nil {
			panic(err)
		}
		if err := enc.Encode(replay(in)); err != nil {
			panic(err)
		}
	}
}
