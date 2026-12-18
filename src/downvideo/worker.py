"""Run one heavy job in a child process.

Loading the models and their native libraries takes hundreds of megabytes, so the
MCP server never does it: each job runs here and the memory is freed on exit. It
also keeps those imports away from the server's stdin reader, which deadlocks
them on Windows.

Protocol: one JSON request on stdin; on stdout, one JSON line per event and a
final {"result": ...} or {"error": ...}.
"""

import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from .errors import Cancelled

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


# -- tasks (child side) ----------------------------------------------------
def _link(args: dict, send):
    from . import pipeline

    return pipeline.process_link(on_event=send, **args)


def _files(args: dict, send):
    """Transcribe [(source, output), ...], loading the model once."""
    from . import pipeline

    files, results = args.pop("files"), []
    for i, (src, out) in enumerate(files, 1):
        if len(files) > 1:
            send({"event": "log", "text": f"[{i}/{len(files)}] {Path(src).name}"})
        results.append(pipeline.transcribe_file(src, out, on_event=send, **args))
    return results


def _info(args: dict, send):
    from . import pipeline

    return pipeline.video_info(**args)


def _doctor(args: dict, send):
    from . import doctor

    return doctor.report()


TASKS = {"link": _link, "files": _files, "info": _info, "doctor": _doctor}


def _exit_with(parent: int) -> None:
    """Stop this process and its children if the server goes away."""
    if sys.platform != "win32":
        return
    import ctypes

    kernel = ctypes.windll.kernel32
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    handle = kernel.OpenProcess(0x00100000, False, parent)  # SYNCHRONIZE
    if not handle:
        return

    def wait():
        kernel.WaitForSingleObject(handle, 0xFFFFFFFF)
        _kill_tree(os.getpid())

    threading.Thread(target=wait, daemon=True).start()


def main() -> None:
    # Only the protocol may use stdout: anything else printed goes to stderr.
    reply = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)
    request = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    _exit_with(request["parent"])

    def send(message: dict) -> None:
        reply.write(json.dumps(message, ensure_ascii=False) + "\n")
        reply.flush()

    try:
        send({"result": TASKS[request["task"]](request["args"], send)})
    except Exception as e:  # noqa: BLE001
        send({"error": str(e) or type(e).__name__})


# -- launcher (server side) ------------------------------------------------
def _kill_tree(pid: int) -> None:
    """Kill a process and everything it started (yt-dlp, ffmpeg)."""
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            creationflags=_NO_WINDOW,
        )
    else:
        os.killpg(pid, signal.SIGKILL)


def run(task: str, args: dict | None = None, on_event=lambda e: None, cancelled=lambda: False):
    """Run a task in a child process and return its result.

    Raises Cancelled when `cancelled()` turns true and RuntimeError when the task
    fails or the process dies.
    """
    request = json.dumps({"task": task, "args": args or {}, "parent": os.getpid()})
    with tempfile.TemporaryFile() as log:
        process = subprocess.Popen(
            [sys.executable, "-m", "downvideo.worker"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=log,
            creationflags=_NO_WINDOW,
            start_new_session=sys.platform != "win32",
        )
        process.stdin.write(request.encode("utf-8"))
        process.stdin.close()
        finished, stopped = threading.Event(), threading.Event()

        def watch():
            while not finished.wait(0.5):
                if cancelled():
                    stopped.set()
                    _kill_tree(process.pid)
                    return

        threading.Thread(target=watch, daemon=True).start()
        reply = None
        try:
            for line in process.stdout:
                message = json.loads(line.decode("utf-8"))
                if "event" in message:
                    on_event(message)
                else:
                    reply = message
            process.wait()
        finally:
            finished.set()
            process.stdout.close()

        if stopped.is_set():
            raise Cancelled
        if reply is None:
            log.seek(0)
            tail = log.read()[-500:].decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"el proceso terminó con código {process.returncode}: {tail}")
    if "error" in reply:
        raise RuntimeError(reply["error"])
    return reply["result"]


if __name__ == "__main__":
    main()
