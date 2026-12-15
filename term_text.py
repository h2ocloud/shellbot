"""Text that goes into a terminal tab as words, never as keys. Leaf module: stdlib only.

A tab gets words as one bracketed paste (tmux paste-buffer -p, or ESC[200~ … ESC[201~ written by hand); an
ESC[201~ inside the words would end the paste early and the rest would reach the program as typed keys. Where
there is no bracketed paste (a tab without tmux), a carriage return in the words is an Enter. Keys that are
meant as keys (Esc to interrupt, Ctrl-C, Ctrl-U, the Enter that submits, sfctl's key commands) are written by
their own calls (Session.write, tmux send-keys), never through these."""
import re

# Everything a paste may not carry: C0 but the tab and the newline, DEL, C1 (an 8-bit CSI is one of them).
_PASTE_UNSAFE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")
# An outside bot's words, stricter (even_live.sanitize keeps the same set out of the glasses' text).
_CONTROLS = re.compile(r"[\x00-\x09\x0b-\x1f\x7f-\x9f  ]")


def _newlines(text) -> str:
    return str(text or "").replace("\r\n", "\n").replace("\r", "\n")


def paste_safe(text) -> str:
    """Words as they may be pasted into a tab: a carriage return becomes a newline (CRLF one newline); ESC, C1 and
    every other control character but the tab and the newline are dropped. Printable text is left as written."""
    return _PASTE_UNSAFE.sub("", _newlines(text))


def strip_controls(text) -> str:
    """For an outside bot's words: as paste_safe, and also a tab becomes a space and U+2028/U+2029 are dropped."""
    return _CONTROLS.sub("", _newlines(text).replace("\t", " "))
