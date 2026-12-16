"""The computer's own window for choosing files: Finder on a Mac, Explorer on Windows.

A web page is never told where a file is, so the server asks instead. That works because it runs on the
computer the person is sitting at. Each window is its own short program, as these must run on the main thread.
"""

import os
import subprocess
import sys
import threading
from importlib.util import find_spec
from typing import Literal

What = Literal["any", "file", "folder"]

# One Mac window can choose either. Arguments are passed in, never put into the script.
MAC = """
function run([what, start]) {
  ObjC.import("AppKit");
  const app = $.NSApplication.sharedApplication;
  app.setActivationPolicy($.NSApplicationActivationPolicyAccessory);
  app.finishLaunching; // without this the window shows, but is not a proper one
  const panel = $.NSOpenPanel.openPanel;
  panel.canChooseFiles = what !== "folder";
  panel.canChooseDirectories = what !== "file";
  panel.allowsMultipleSelection = false;
  panel.message = what === "folder" ? "Choose the folder where files are saved" : "Choose a file or folder";
  panel.prompt = "Choose";
  if (start) panel.directoryURL = $.NSURL.fileURLWithPath(start);
  panel.level = $.NSFloatingWindowLevel;
  app.activateIgnoringOtherApps(true);
  return panel.runModal == $.NSModalResponseOK ? ObjC.unwrap(panel.URL.path) : "";
}
"""
OTHER = """
import sys, tkinter
from tkinter import filedialog
what, start = sys.argv[1:]
root = tkinter.Tk()
root.withdraw()
root.attributes("-topmost", True)
ask = filedialog.askdirectory if what == "folder" else filedialog.askopenfilename
title = "Choose a folder" if what == "folder" else "Choose a file"
sys.stdout.buffer.write((ask(parent=root, title=title, initialdir=start or None) or "").encode("utf-8"))
"""


def kind() -> Literal["any", "separate", ""]:
    """Whether one window chooses files and folders alike, or each has its own. Empty if none can be shown."""
    if os.environ.get("SSH_CONNECTION"):
        return ""  # it would open on a screen that nobody is looking at
    if sys.platform == "darwin":
        return "any"
    screen = sys.platform == "win32" or os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
    return "separate" if screen and find_spec("_tkinter") else ""


class Dialog:
    """One window at a time."""

    def __init__(self):
        self._lock = threading.Lock()
        self._running: subprocess.Popen[bytes] | None = None

    def choose(self, what: What, start: str = "") -> str | None:
        """Waits for the person. Empty if they cancelled, None if a window is open already."""
        if not self._lock.acquire(blocking=False):
            return None
        try:
            start = start if os.path.isdir(start) else ""
            self._running = subprocess.Popen(
                command(what, start), stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL
            )
            out, problem = self._running.communicate()
            if self._running.returncode > 0:
                raise OSError(problem.decode(errors="replace").strip()[-200:] or "The window did not open.")
            return out.decode("utf-8").rstrip("\r\n")
        finally:
            self._running = None
            self._lock.release()

    def close(self) -> None:
        if running := self._running:
            running.terminate()


def command(what: What, start: str) -> list[str]:
    if sys.platform == "darwin":
        return ["/usr/bin/osascript", "-l", "JavaScript", "-e", MAC, what, start]
    return [sys.executable, "-c", OTHER, what, start]
