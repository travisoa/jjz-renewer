"""Terminal input for the owner's private values: each typed character shows as *."""

from getpass import getpass
import sys
import termios
import tty


def masked_input(prompt: str) -> str:
    """Read one line from the terminal, echoing * per character; the value itself is never shown.

    Backspace removes a character and Ctrl-U clears the line. Without a terminal, getpass
    reads the line instead and echoes nothing.
    """
    try:
        fd = sys.stdin.fileno()
        saved = termios.tcgetattr(fd)
    except (AttributeError, ValueError, OSError, termios.error):
        return getpass(prompt)
    out = sys.stderr  # stdout carries only the final JSON line
    typed = []
    try:
        # Keys arrive one at a time without echo; Ctrl-C still interrupts. Like getpass, this
        # discards keys typed before the prompt, such as a stray Enter.
        tty.setcbreak(fd)
        out.write(prompt)
        out.flush()
        while True:
            char = sys.stdin.read(1)
            if char in ("\r", "\n") or (char in ("", "\x04") and typed):
                break
            if char in ("", "\x04"):
                raise EOFError
            if char in ("\x7f", "\b"):
                if typed:
                    typed.pop()
                    out.write("\b \b")
            elif char == "\x15":
                out.write("\b \b" * len(typed))
                typed.clear()
            elif char.isprintable():
                typed.append(char)
                out.write("*")
            out.flush()
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, saved)
        out.write("\n")
        out.flush()
    return "".join(typed)
