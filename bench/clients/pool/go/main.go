// Many callers on one net/http transport. See ../README.md for the protocol with run.py.
package main

import (
	"bufio"
	"fmt"
	"io"
	"net/http"
	"os"
	"strconv"
	"sync"
	"sync/atomic"
	"time"
)

func main() {
	var numbers [4]int
	for i := range numbers {
		numbers[i], _ = strconv.Atoi(os.Args[i+2])
	}
	url, connections, callers := "http://127.0.0.1:"+os.Args[1]+"/small", numbers[0], numbers[1]
	client := &http.Client{Transport: &http.Transport{MaxConnsPerHost: connections, MaxIdleConnsPerHost: connections, DisableCompression: true}}
	run := func(n int) []time.Duration {
		took := make([]time.Duration, n)
		var next atomic.Int64
		var all sync.WaitGroup
		for range callers {
			all.Go(func() {
				for i := next.Add(1) - 1; i < int64(n); i = next.Add(1) - 1 {
					start := time.Now()
					reply, err := client.Get(url)
					if err != nil {
						panic(err)
					}
					data, err := io.ReadAll(reply.Body)
					reply.Body.Close()
					if err != nil || reply.StatusCode != 200 || len(data) != 13 {
						panic(fmt.Sprint("bad reply ", reply.StatusCode, len(data), err))
					}
					took[i] = time.Since(start)
				}
			})
		}
		all.Wait()
		return took
	}
	input := bufio.NewReader(os.Stdin)
	run(numbers[2])
	fmt.Println("ready")
	input.ReadString('\n')
	took := run(numbers[3])
	fmt.Println("done")
	input.ReadString('\n')
	output := bufio.NewWriter(os.Stdout)
	for _, each := range took {
		fmt.Fprintln(output, each.Nanoseconds())
	}
	output.Flush()
}
