"""Exit codes and the exceptions shared by every layer."""

# Documented in `downvideo guide` and AGENTS.md.
EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2
EXIT_DOWNLOAD = 3
EXIT_TRANSCRIBE = 4
EXIT_CANCELLED = 130


class DownVideoError(RuntimeError):
    """Expected failure with a message meant for the user. `code` is the CLI exit code."""

    def __init__(self, msg: str, code: int = EXIT_ERROR):
        super().__init__(msg)
        self.code = code


class Cancelled(RuntimeError):
    """The user asked a running download or transcription to stop."""

    def __init__(self):
        super().__init__("cancelado por el usuario")
