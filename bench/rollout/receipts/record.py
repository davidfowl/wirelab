"""An optional observer of bench.rollout.run. All clocks are supervisor observations."""
from time import monotonic_ns

LIMIT = 1_000_000


class Recorder:
    def __init__(self):
        self.origin = monotonic_ns()
        self.connections = []
        self.attempts = []
        self.processes = []

    def now(self):
        return monotonic_ns() - self.origin

    def start(self, who):
        self.processes.append(dict(who=who, start=self.now()))

    def stop(self):
        self.processes[-1]["stop"] = self.now()

    def report(self, who, words):
        end = self.now()
        proc = self.processes[-1]
        if (proc["who"] != who or len(words) < 2 or words[0] != "Posts"
                or not all(w.isdecimal() for w in words[1:]) or int(words[1]) != len(words) - 2):
            raise ValueError("incomplete application report")
        proc.update(end=end, posts=list(map(int, words[2:])))

    def connected(self, seed, number):
        if number != len(self.connections) + 1:
            raise ValueError("unexpected connection number")
        self.connections.append([seed, self.now(), None, None])

    def first_reply(self, number, who):
        self.connections[number - 1][2:] = self.now(), who

    def begin(self, connection):
        if len(self.attempts) >= LIMIT:
            raise ValueError("POST recording limit")
        self.attempts.append([connection, self.now(), None, "pending"])
        return len(self.attempts)

    def end(self, number, who):
        attempt = self.attempts[number - 1]
        if attempt[-1] != "pending":
            raise ValueError("duplicate client outcome")
        attempt[2:] = self.now(), who

    def data(self):
        return dict(connections=self.connections, attempts=self.attempts, processes=self.processes)
