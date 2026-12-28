"""Standalone owner-side picker. Only fixed random tickets cross the UI boundary."""
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from addproject import add_project, pick_folder, Refused


def confirm(lines):
    # Avoid GTK markup, bidi controls and embedded newlines in filenames.
    message = "Import this project into InterLLM?\nEach publication requires your signature.\n\n"
    message += "\n".join(ascii(line)[1:-1] for line in lines[:8])
    if shutil.which("zenity", path="/usr/bin"):
        cmd = ["/usr/bin/zenity", "--question", "--no-markup", "--title=InterLLM", "--text=" + message]
    elif shutil.which("kdialog", path="/usr/bin"):
        import html
        cmd = ["/usr/bin/kdialog", "--title", "InterLLM", "--yesno", html.escape(message)]
    else:
        return False
    return subprocess.run(cmd, stdin=subprocess.DEVNULL, timeout=120).returncode == 0


def choose():
    path = pick_folder()
    if not path:
        return "cancelled"
    lines = []
    def ask(_):
        return "y" if confirm(lines) else "n"
    try:
        add_project(path, None, ask=ask, out=lines.append)
    except Refused as exc:
        return "cancelled" if str(exc).startswith("cancelled") else "refused"
    return "added"


def serve():
    run = Path(os.environ["AGENT_DATA_DIR"]) / "run"
    request, result = run / "choose", run / "choice.json"
    while True:
        time.sleep(0.5)
        try:
            st = request.lstat()
            if not request.is_file() or request.is_symlink() or st.st_size != 32 or time.time() - st.st_mtime > 15:
                request.unlink(missing_ok=True)
                continue
            ticket = request.read_text()
            if not re.fullmatch("[0-9a-f]{32}", ticket):
                request.unlink(missing_ok=True)
                continue
        except FileNotFoundError:
            continue
        try:
            state = choose()
        except Exception:
            state = "refused"
        tmp = run / ("choice-" + ticket)
        with tmp.open("x") as f:
            json.dump({"ticket": ticket, "state": state}, f)
        os.replace(tmp, result)
        request.unlink(missing_ok=True)


if __name__ == "__main__":
    serve()
