"""Run a command in a private network namespace, so fixed test ports cannot collide.

Usage: python tools/netns.py <command> [args...]

The command gets its own loopback interface and nothing else. Two agents can then
run the same server tests at the same moment. It needs Linux and the right to
create a network namespace, which root in a container usually has. There is no
outside network inside, so build first. IPv6 loopback may be missing."""
import ctypes, fcntl, os, socket, struct, sys
libc = ctypes.CDLL(None, use_errno=True)
if libc.unshare(0x40000000) != 0:  # CLONE_NEWNET
    raise OSError(ctypes.get_errno(), "unshare")
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
name = b"lo".ljust(16, b"\0")
flags = struct.unpack("16sH", fcntl.ioctl(s, 0x8913, name + b"\0" * 16)[:18])[1]  # SIOCGIFFLAGS
fcntl.ioctl(s, 0x8914, struct.pack("16sH", name, flags | 1) + b"\0" * 14)  # SIOCSIFFLAGS, IFF_UP
s.close()
os.execvp(sys.argv[1], sys.argv[1:])
