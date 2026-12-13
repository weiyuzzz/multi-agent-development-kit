"""Private fixed protocol. EOF ends the counter even when paused."""

import sys
from threading import Lock, Thread
from time import sleep


def main():
    lock = Lock()
    count = 0
    state = "running"

    def tick():
        nonlocal count
        while True:
            sleep(0.02)
            with lock:
                if state == "running":
                    count += 1

    Thread(target=tick, daemon=True).start()
    print("start running 0", flush=True)
    for line in sys.stdin:
        action = line.rstrip("\n")
        with lock:
            if action == "pause" and state == "running":
                state = "paused"
            elif action == "resume" and state == "paused":
                state = "running"
            elif action == "stop":
                print("stop stopping", count, flush=True)
                return
            elif action != "progress":
                raise SystemExit(2)
            print(action, state, count, flush=True)
    raise SystemExit(3)


if __name__ == "__main__":
    main()
