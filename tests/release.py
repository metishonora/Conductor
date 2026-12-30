"""End-to-end verification of the extracted packages, not a developer workspace."""

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]


def launcher(runtime):
    # Keep automation headless. Capture the URL handed to the OS browser.
    script = """import runpy,webbrowser
webbrowser.open=lambda url:print('open',url,flush=True)
runpy.run_path('start.py',run_name='__main__')"""
    child = subprocess.Popen(
        [sys.executable, "-BS", "-c", script],
        cwd=runtime,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        url = child.stdout.readline().strip().decode()
        address = re.fullmatch(r"http://127\.0\.0\.1:([0-9]+)/", url)
        if not address or child.poll() is not None:
            raise AssertionError("Launcher did not publish its local URL")
        port = int(address[1])
        for _ in range(3):
            if child.stdout.readline().strip().decode() == "open " + url:
                break
        else:
            raise AssertionError("Launcher failed to hand off the expected URL")
        conn = HTTPConnection("127.0.0.1", port, timeout=8)
        conn.request("GET", "/")
        response = conn.getresponse()
        assert response.status == 200
        body = response.read().decode()
        conn.close()
        info = json.loads(
            body.split('<script id="data" type="application/json">', 1)[1].split("</script>", 1)[0]
        )
        assert len(info["tasks"]) == 5 and info["mode"] == "demo"
        conn = HTTPConnection("127.0.0.1", port, timeout=8)
        conn.request(
            "POST",
            "/api/action",
            '{"action":"shutdown"}',
            {
                "X-Conductor": info["token"],
                "Origin": url.rstrip("/"),
                "Content-Type": "application/json",
            },
        )
        assert conn.getresponse().status == 200
        conn.close()
        assert child.wait(timeout=10) == 0
        print(
            "PASS: extracted start.py, automatic browser handoff, demo, graceful shutdown", flush=True
        )
    finally:
        if child.poll() is None:
            child.kill()
        child.communicate()


def verify(tmp):
    name = "Conductor-Phase2.2"
    for folder in (name, name + "-preview"):
        path = BASE / (folder + ".zip")
        print(path.name, hashlib.sha256(path.read_bytes()).hexdigest(), flush=True)
        with zipfile.ZipFile(path) as z:
            assert z.testzip() is None
            assert all(
                item.startswith(folder + "/") and ".." not in item.split("/") for item in z.namelist()
            )
            if folder.endswith("preview"):
                assert len(z.namelist()) == 2
            z.extractall(tmp)
    runtime = tmp / name
    preview = tmp / (name + "-preview") / "Conductor.html"
    assert (runtime / "Conductor.html").read_bytes() == preview.read_bytes()
    for f in runtime.rglob("*"):
        if f.is_file():
            assert f.read_bytes() == (BASE / f.relative_to(runtime)).read_bytes(), f.name
    launcher(runtime)
    env = dict(
        os.environ, PYTHON=sys.executable, CONDUCTOR_RUNTIME=str(runtime), CONDUCTOR_HTML=str(preview)
    )

    def browser(test):
        subprocess.run(["node", "tests/" + test + ".mjs"], cwd=BASE, env=env, timeout=165, check=True)

    with ThreadPoolExecutor(max_workers=3) as workers:
        list(workers.map(browser, ("console", "preview", "dashboard", "planning")))
    print("PASS: packaged runtime and offline preview", flush=True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as work:
        verify(Path(work).resolve() / "윈도우 한글 배포 시험")
