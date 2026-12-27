#ifndef WL_HTTP_DATE_H
#define WL_HTTP_DATE_H

#include <stdio.h>
#include <time.h>

static inline const char *wl_http_date(time_t now)
{
    static const char *const days[] = {"Sun","Mon","Tue","Wed","Thu","Fri","Sat"};
    static const char *const months[] = {
        "Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"
    };
    /* Refresh on any change, including a backwards wall-clock adjustment.
     * Each worker copies its own stamp into the head before the next call. */
    static _Thread_local time_t second = -1;
    static _Thread_local char text[30];
    if (now < 0) return NULL;
    if (now == second) return text;
    struct tm t;
    if (!gmtime_r(&now, &t) || t.tm_year > 8099) return NULL;
    second = -1;
    if (snprintf(text, sizeof text, "%s, %02d %s %04d %02d:%02d:%02d GMT",
                    days[t.tm_wday], t.tm_mday, months[t.tm_mon], t.tm_year + 1900,
                    t.tm_hour, t.tm_min, t.tm_sec) != 29) return NULL;
    second = now;
    return text;
}

#endif
