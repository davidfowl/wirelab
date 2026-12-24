package main

import (
	"testing"
	"time"
)

func TestOriginDate(t *testing.T) {
	now := time.Unix(784111777, 0)
	good := "Sun, 06 Nov 1994 08:49:37 GMT"
	for _, sample := range []struct {
		lines []string
		ok    bool
	}{
		{nil, false}, {[]string{good, good}, false},
		{[]string{good}, true},
		{[]string{"Sun, 06 Nov 1994 08:49:36 GMT"}, true},
		{[]string{"Sun, 06 Nov 1994 08:49:35 GMT"}, false},
		{[]string{"Sun, 06 Nov 1994 08:49:38 GMT"}, false},
		{[]string{"Mon, 06 Nov 1994 08:49:37 GMT"}, false},
		{[]string{"Sunday, 06-Nov-94 08:49:37 GMT"}, false},
	} {
		if validDate(sample.lines, now, now) != sample.ok {
			t.Errorf("unexpected Date verdict for %q", sample.lines)
		}
	}
}
