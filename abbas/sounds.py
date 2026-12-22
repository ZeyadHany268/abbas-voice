"""Every sound عباس makes, in one place so they cannot be confused.

Three different jobs:

* :func:`heard` — a short high blip the instant the detector decides speech has
  started. It means "I am listening", and it fires before any transcription, so
  it costs him nothing to wait for the answer.
* :func:`action` — a shorter, higher tick when an action actually fired. It
  means "done", and it is deliberately not the listening blip.
* :func:`alarm` — the timer. Longer and lower, because a timer has to be
  noticed rather than acknowledged.

No dependency: ``winsound`` ships with Windows. Every call falls back to the
terminal bell and never raises, so a machine without a sound card cannot take
the assistant down.
"""

from __future__ import annotations

import threading

HEARD = (1200, 90)
ACTION = (1800, 45)
MISSED = (600, 120)
ALARM = ((880, 220), (660, 220))

__all__ = ["HEARD", "ACTION", "MISSED", "ALARM", "play", "heard", "action", "missed", "alarm", "in_background"]


def play(freq: int, ms: int) -> bool:
    try:
        import winsound

        winsound.Beep(int(freq), int(ms))
        return True
    except Exception:
        print("\a", end="", flush=True)
        return False


def pattern(steps) -> None:
    for freq, ms in steps:
        play(freq, ms)


def heard() -> bool:
    return play(*HEARD)


def action() -> bool:
    return play(*ACTION)


def missed() -> None:
    """Two low blips: "I am here, but I heard no command"."""
    pattern((MISSED, MISSED))


def alarm() -> None:
    pattern(ALARM * 2)


def in_background(func, *args) -> threading.Thread:
    """Play without holding up the loop: a blocking beep would delay capture."""
    thread = threading.Thread(target=func, args=args, daemon=True)
    thread.start()
    return thread
