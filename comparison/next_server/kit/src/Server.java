import java.io.IOException;
import java.lang.management.ManagementFactory;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.StandardSocketOptions;
import java.nio.channels.ServerSocketChannel;
import java.nio.channels.SocketChannel;

/** Starts the loops and hands them connections. This thread never touches HTTP. */
final class Server {
    public static void main(String[] args) throws Exception {
        if (args.length != 1) {
            System.err.println("usage: server PORT");
            System.exit(2);
        }
        int port = Integer.parseInt(args[0]);
        int count = Math.max(2, Math.min(8, Runtime.getRuntime().availableProcessors()));
        int perLoop = connections() / count;

        Loop[] loops = new Loop[count];
        for (int i = 0; i < count; i++) loops[i] = new Loop(perLoop, count);

        ServerSocketChannel listener = ServerSocketChannel.open();
        listener.setOption(StandardSocketOptions.SO_REUSEADDR, true);
        // Connections inherit this. Left alone the kernel grows it to megabytes for a client whose
        // requests are not being read, and all connections share the kernel's memory.
        listener.setOption(StandardSocketOptions.SO_RCVBUF, Limits.RECEIVE_BUFFER);
        listener.bind(new InetSocketAddress(InetAddress.getByAddress(new byte[] {127, 0, 0, 1}), port), 4096);

        for (int i = 0; i < count; i++) new Thread(loops[i], "loop-" + i).start();
        accept(listener, loops);
    }

    private static void accept(ServerSocketChannel listener, Loop[] loops) throws InterruptedException {
        int next = 0;
        while (true) {
            SocketChannel c = null;
            try {
                c = listener.accept();
                c.setOption(StandardSocketOptions.TCP_NODELAY, true);
                loops[next].add(c);
                next = (next + 1) % loops.length;
            } catch (Throwable e) {
                if (c != null) {                    // the client was gone already
                    try {
                        c.close();
                    } catch (IOException ignored) {
                        // Then there is nothing to close.
                    }
                } else {                            // most likely no descriptor is left
                    for (Loop l : loops) l.makeRoom();
                    Thread.sleep(20);
                }
            }
        }
    }

    /** The connection limit, lower when the process may not open that many files. */
    private static int connections() {
        long files = Long.MAX_VALUE;
        if (ManagementFactory.getOperatingSystemMXBean()
                instanceof com.sun.management.UnixOperatingSystemMXBean os) {
            files = os.getMaxFileDescriptorCount();
        }
        return (int) Math.max(16, Math.min(Limits.CONNECTIONS, files - 64));
    }
}
