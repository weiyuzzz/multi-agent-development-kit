"""Private #92 child. EOF also covers an abruptly terminated launcher."""

import _thread
import os
import sys
import threading
import time

from ..windows_monitor.__main__ import main


def _parent_pipe():
    try:
        while os.read(0, 1):
            pass
    except OSError:
        # A disconnected Windows pipe can report an error instead of EOF.
        pass
    finally:
        _thread.interrupt_main()
        # A blocked network operation may defer KeyboardInterrupt. Only exit ourselves.
        time.sleep(5)
        os._exit(130)


if __name__ == "__main__":
    # The monitor reports in Chinese, including while handling KeyboardInterrupt.
    # Only change this private worker's redirected streams, never the console or parent.
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and not stream.isatty():
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        threading.Thread(target=_parent_pipe, daemon=True).start()
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130) from None
