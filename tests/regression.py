"""Legacy limited grammar only. Compare the precise boundary with the Lean fold."""
import subprocess

def run(command, data):
    process = subprocess.run(command, input=data, capture_output=True, timeout=15)
    expected_exit = 1 if command[0] == "dotnet" and not process.stdout.startswith(b"done ") else 0
    assert process.returncode == expected_exit, process.stderr
    return process.stdout

get = b"GET / HTTP/1.1\r\nHost: localhost\r\n\r\n"
post = b"POST /echo HTTP/1.1\r\nHost: localhost\r\nContent-Length: "
cases = [get, get+get, get[:-1], b"", get.replace(b"\r\n",b"\n"), get.replace(b"localhost",b"x"),
         post+b"2\r\n\r\n\0\xff"+get, post+b"2\r\n\r\nx", post+b"0\r\n\r\n",
         post+b"1048577\r\n\r\n", post+b"x\r\n\r\n", post+b"1\r\nContent-Length: 1\r\n\r\n",
         post+b"4096\r\n\r\n"+bytes(range(256))*16+get, b"A"*8193]
for i,wire in enumerate(cases):
    ref = run(["lean/frame"],wire)
    assert ref.split()[0] in (b"done",b"reject",b"incomplete")
    for cmd in [["comparison/blood-frame/frame"],["dotnet","dafny/bin/Release/net11.0/Http11.dll"]]:
        actual = run(cmd,wire)
        assert actual == ref, (i,cmd,ref,actual)
print(len(cases),"limited-profile status and offset comparisons passed for Lean, Blood and Dafny/C#")
