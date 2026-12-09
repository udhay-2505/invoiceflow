"""Development email backend.

Django's console backend writes each email to stdout. On Windows consoles (cp1252) any
character outside that codepage, e.g. "₹" in an invoice email, raises UnicodeEncodeError
and the send fails. This backend writes the same output but escapes characters the console
can't show, so emails in dev never fail because of the terminal.
"""

from __future__ import annotations

from django.core.mail.backends.console import EmailBackend as DjangoConsoleBackend


class ConsoleEmailBackend(DjangoConsoleBackend):
    def write_message(self, message):
        msg = message.message()
        charset = msg.get_charset().get_output_charset() if msg.get_charset() else "utf-8"
        text = msg.as_bytes().decode(charset)
        encoding = getattr(self.stream, "encoding", None) or "utf-8"
        text = text.encode(encoding, errors="backslashreplace").decode(encoding)
        self.stream.write(f"{text}\n")
        self.stream.write("-" * 79)
        self.stream.write("\n")
