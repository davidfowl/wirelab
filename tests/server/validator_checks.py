"""Wire oracle for RFC 9110 5.6.7 and 13.2, with an immutable selected representation."""
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from itertools import product
from tests.server.condition_checks import exchange, lines, TAG, OTHER, WEAK, START, WAIT, CHUNKS, NEXT
from tests.direct_checks import DIRECT,server

MODIFIED=datetime(2000,2,29,12,34,56,tzinfo=timezone.utc)
def imf(dt):
    return format_datetime(dt,usegmt=True).encode('ascii')

def spellings(dt):
    yield imf(dt)
    yield dt.strftime('%A, %d-%b-%y %H:%M:%S GMT').encode('ascii')
    yield dt.strftime('%a %b %e %H:%M:%S %Y').encode('ascii')
    yield dt.strftime('%a %b %d %H:%M:%S %Y').encode('ascii')

BEFORE,EQUAL,AFTER=[imf(MODIFIED+timedelta(seconds=s)) for s in (-1,0,1)]
DATES=[([],None),([BEFORE],-1),([EQUAL],0),([AFTER],1),([b'invalid'],None),([BEFORE,AFTER],None)]
IUS=b'If-Unmodified-Since'
IMS=b'If-Modified-Since'
def check(port):
    count=0
    for method,a,b,(u,du),(s,ds) in product((b'GET',b'HEAD'),(None,TAG,WEAK),(None,OTHER,WEAK),DATES,DATES):
        # Precedence is independent of arrival order. Mix opposite name orders.
        positive=lines(b'If-Match',[a] if a else [])+lines(IMS,s)
        negative=lines(b'If-None-Match',[b] if b else [])+lines(IUS,u)
        if a is not None and a!=TAG: code=412
        elif a is None and du==-1: code=412
        elif b is not None: code=304 if b==WEAK else 200
        elif ds is not None and ds>=0: code=304
        else: code=200
        exchange(port,positive+negative if method==b'GET' else negative+positive,code,method)
        count+=1
    for delta in (-1,0,1):
        for stamp in spellings(MODIFIED+timedelta(seconds=delta)):
            exchange(port,lines(IMS,[stamp]),200 if delta<0 else 304)
            exchange(port,lines(IUS,[stamp]),412 if delta<0 else 200)
    for stamp in spellings(datetime(1994,11,6,8,49,37,tzinfo=timezone.utc)):
        exchange(port,lines(IUS,[stamp]),412)
    # Test the century pivot without depending on the day on which this runs.
    year=datetime.now(timezone.utc).year
    for y in [year-49,year+49]:
        dt=datetime(y,3,1,tzinfo=timezone.utc)
        stamp=list(spellings(dt))[1]
        exchange(port,lines(IMS,[stamp]),200 if dt<MODIFIED else 304)
        exchange(port,lines(IUS,[stamp]),412 if dt<MODIFIED else 200)
    for old in (b'Thu, 31 Dec 1998 23:59:60 GMT',b'Mon, 01 Jan 1900 00:00:00 GMT'):
        exchange(port,lines(IUS,[old]),412)
    exchange(port,lines(IMS,[b'Fri, 31 Dec 9999 23:59:59 GMT']),304)
    for invalid in [EQUAL.lower(),EQUAL.replace(b'Tue',b'Mon'),EQUAL.replace(b'GMT',b'UTC'),
                    EQUAL.replace(b'12:34',b'24:34'),EQUAL.replace(b'34:56',b'60:00'),
                    EQUAL.replace(b'34:56',b'34:60'),b'Mon, 29 Feb 2100 00:00:00 GMT',
                    b'Sun, 29 Feb 1900 00:00:00 GMT',b'Tue, 00 Feb 2000 12:34:56 GMT',
                    b'Tue, 29 Feb 2000 12:34:5x GMT',b'Tuesday, 29-Feb-xx 12:34:56 GMT',
                    b'Tue Feb 29 12:34:56 2000x',b'Tue, 29 Feb 2000  12:34:56 GMT',
                    EQUAL+b', '+BEFORE,b'2000-02-29T12:34:56Z',b'']:
        exchange(port,lines(IMS,[invalid])+lines(IUS,[invalid]),200)
    for name,stamp in [(IMS,AFTER),(IUS,BEFORE)]:
        exchange(port,lines(name,[stamp,stamp]),200)
        exchange(port,lines(name,[stamp]),200,path=b'/authority')
        exchange(port,lines(name,[stamp]),204,b'OPTIONS')
        exchange(port,lines(name,[stamp])+b'Content-Length: 3\r\n',200,b'POST',b'/echo',b'abc')
        exchange(port,CHUNKS,400,content=b'0\r\n'+lines(name,[stamp])+b'\r\n',close=True)
    exchange(port,lines(IMS,[EQUAL])+WAIT,304,close=True)
    exchange(port,lines(IUS,[BEFORE])+WAIT,412,close=True)
    fields=lines(IMS,[list(spellings(MODIFIED))[1]])+lines(IUS,[BEFORE])+lines(b'If-Match',[TAG])
    splits=len(START+fields+b'\r\n'+NEXT)-1
    for cut in range(1,splits+1): exchange(port,fields,304,cut=cut)
    print(port,count,'ordered combinations, date syntax, leap year, duplicate and unknown dates,',splits,'two-write schedules passed')

if __name__=='__main__':
    for cmd,port in DIRECT:
        with server(cmd,port): check(port)
