"""Private #92 child. EOF also covers an abruptly terminated launcher."""

import _thread
import os
import threading
import time

from ..windows_monitor.__main__ import main


def _parent_pipe():
    try:
        while os.read(0, 1):
            pass
    finally:
        _thread.interrupt_main()
        # A blocked network operation may defer KeyboardInterrupt. Only exit ourselves.
        time.sleep(5)
        os._exit(130)


if __name__ == "__main__":
    threading.Thread(target=_parent_pipe, daemon=True).start()
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130) from None
