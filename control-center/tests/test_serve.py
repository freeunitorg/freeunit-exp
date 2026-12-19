"""Black-box HTTP tests of the control center.

The tests know nothing about how the server is built, so any variant of the
control center can pass them.  Two ways to run:

  CONTROL_WASM=path/to/wasm_control.wasm python3 -m unittest discover -s tests
      starts `wasmtime serve` (the program named by WASMTIME, default
      "wasmtime") with a temporary state directory.  CONTROL_LOG names a
      file for the log of the server (default: in the state directory, which
      is removed at the end).

  CONTROL_URL=http://127.0.0.1:8080 CONTROL_STATE_FILE=/path/state.json \\
      python3 -m unittest discover -s tests
      uses a server that is already running and reads that state file.

CONTROL_PROFILE is "strict" (default when the tests start wasmtime) or
"core" (default with CONTROL_URL).  The tests write the state file by rename,
as the real writer does.
"""

import http.client
import os
import re
import shutil
import socket
import subprocess
import tempfile
import time
import unittest
from urllib.parse import urlsplit

MAX_STATE = 256 * 1024

# "strict" is the contract of the component: error bodies, the size limit,
# a check of the file and an exact path match.  "core" is what every variant
# must do, among them FreeUnit's own static file route (see static/).
PROFILE = "strict"

SERVER = None
STATE_DIR = None
STATE_FILE = None
HOST = "127.0.0.1"
PORT = None
LOG = None


def free_port():
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        return sock.getsockname()[1]


def request(method, path, headers=None, body=None):
    conn = http.client.HTTPConnection(HOST, PORT, timeout=10)
    try:
        conn.request(method, path, body=body, headers=headers or {})
        response = conn.getresponse()
        data = response.read()
        return response.status, {k.lower(): v for k, v in response.getheaders()}, data
    finally:
        conn.close()


def wait_ready():
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if SERVER is not None and SERVER.poll() is not None:
            raise RuntimeError("the server exited:\n" + open(LOG).read())
        try:
            request("GET", "/")
            return
        except OSError:
            time.sleep(0.2)
    raise RuntimeError("the server did not answer in 30 s")


def setUpModule():
    global SERVER, STATE_DIR, STATE_FILE, HOST, PORT, LOG

    global PROFILE

    url = os.environ.get("CONTROL_URL")
    PROFILE = os.environ.get("CONTROL_PROFILE") or ("core" if url else "strict")

    if url:
        parts = urlsplit(url)
        HOST, PORT = parts.hostname, parts.port or 80
        STATE_FILE = os.environ["CONTROL_STATE_FILE"]
        STATE_DIR = os.path.dirname(STATE_FILE)
        wait_ready()
        return

    component = os.environ.get("CONTROL_WASM")
    program = os.environ.get("WASMTIME", "wasmtime")

    if not component or not shutil.which(program):
        raise unittest.SkipTest("set CONTROL_WASM and install wasmtime, or set CONTROL_URL")

    STATE_DIR = tempfile.mkdtemp(prefix="control-state-")
    STATE_FILE = os.path.join(STATE_DIR, "state.json")
    PORT = free_port()
    LOG = os.environ.get("CONTROL_LOG") or os.path.join(STATE_DIR, "serve.log")

    with open(LOG, "w") as log:
        SERVER = subprocess.Popen(
            [
                program, "serve",
                "--addr", f"{HOST}:{PORT}",
                "-S", "cli=y",
                "--env", "WASM_CONTROL_STATE=/state/state.json",
                "--dir", f"{STATE_DIR}::/state",
                component,
            ],
            stdout=log, stderr=subprocess.STDOUT,
        )

    wait_ready()


def tearDownModule():
    if SERVER is not None:
        SERVER.terminate()
        try:
            SERVER.wait(timeout=10)
        except subprocess.TimeoutExpired:
            SERVER.kill()

        shutil.rmtree(STATE_DIR, ignore_errors=True)


def write_state(data):
    """Replace the state file by rename; None removes it."""
    if data is None:
        try:
            os.unlink(STATE_FILE)
        except FileNotFoundError:
            pass
        return

    if isinstance(data, str):
        data = data.encode()

    tmp = STATE_FILE + ".tmp"

    with open(tmp, "wb") as f:
        f.write(data)

    os.replace(tmp, STATE_FILE)


class ControlTest(unittest.TestCase):
    def setUp(self):
        write_state('{"updated":"2026-01-01T00:00:00Z"}')

    def test_index_page_and_headers(self):
        status, headers, body = request("GET", "/")

        self.assertEqual(status, 200)
        self.assertTrue(headers["content-type"].startswith("text/html"))
        self.assertIn(b"<h1>Control center</h1>", body)
        self.assertIn(b'<script src="/app.js">', body)
        self.assertIsNone(re.search(rb"<script(?![^>]*\ssrc=)", body), "no inline script")
        self.assertIsNone(re.search(rb"<style|\sstyle=", body), "no inline style")

        csp = headers["content-security-policy"]
        self.assertIn("default-src 'none'", csp)
        self.assertIn("script-src 'self'", csp)
        self.assertNotIn("unsafe-inline", csp)
        self.assertEqual(headers["x-content-type-options"], "nosniff")
        self.assertEqual(headers["referrer-policy"], "no-referrer")
        self.assertEqual(headers["cache-control"], "no-cache")

    def test_assets_and_conditional_requests(self):
        for path, ctype in (("/app.js", "javascript"), ("/app.css", "text/css"), ("/", "text/html")):
            status, headers, body = request("GET", path)
            self.assertEqual(status, 200, path)
            self.assertIn(ctype, headers["content-type"], path)
            self.assertTrue(body, path)

            etag = headers["etag"]
            status, headers, body = request("GET", path, {"If-None-Match": etag})
            self.assertEqual((status, body), (304, b""), path)
            self.assertEqual(headers["etag"], etag, path)

    def test_state_is_served_as_it_is(self):
        text = '{"updated":"2026-12-19T21:00:00Z","agents":[{"id":"a","status":"up"}]}\n'
        write_state(text)

        status, headers, body = request("GET", "/state.json")

        self.assertEqual(status, 200)
        self.assertEqual(headers["content-type"], "application/json")
        self.assertEqual(body, text.encode())
        self.assertEqual(headers["x-content-type-options"], "nosniff")
        self.assertIn("etag", headers)
        self.assertEqual(request("GET", "/state.json?t=1")[2], text.encode())

    def test_state_conditional_request(self):
        write_state('{"a":1}')
        _, headers, _ = request("GET", "/state.json")
        etag = headers["etag"]

        status, headers, body = request("GET", "/state.json", {"If-None-Match": etag})
        self.assertEqual((status, body), (304, b""))
        self.assertEqual(headers["etag"], etag)

        status, _, _ = request("GET", "/state.json", {"If-None-Match": "*"})
        self.assertEqual(status, 304)

        write_state('{"a":12345}')
        status, headers, body = request("GET", "/state.json", {"If-None-Match": etag})
        self.assertEqual((status, body), (200, b'{"a":12345}'))
        self.assertNotEqual(headers["etag"], etag)

    def test_state_conditional_request_on_two_lines(self):
        # RFC 9110, section 5.3: repeated field lines are one list.
        write_state('{"a":1}')
        _, headers, _ = request("GET", "/state.json")
        etag = headers["etag"]

        conn = http.client.HTTPConnection(HOST, PORT, timeout=10)
        try:
            conn.putrequest("GET", "/state.json")
            conn.putheader("If-None-Match", '"other"')
            conn.putheader("If-None-Match", etag)
            conn.endheaders()
            response = conn.getresponse()
            body = response.read()
            status = response.status
        finally:
            conn.close()

        self.assertEqual((status, body), (304, b""))

    def test_state_missing(self):
        write_state(None)

        status, headers, body = request("GET", "/state.json")

        if PROFILE == "core":
            self.assertIn(status, (404, 503))
            return

        self.assertEqual(status, 503)
        self.assertEqual(headers["content-type"], "application/json")
        self.assertIn(b'"error"', body)

    def test_state_size_limit(self):
        if PROFILE != "strict":
            self.skipTest("the size limit is part of the strict profile")

        edge = b"{" + b" " * (MAX_STATE - 2) + b"}"
        self.assertEqual(len(edge), MAX_STATE)
        write_state(edge)
        status, _, body = request("GET", "/state.json")
        self.assertEqual((status, len(body)), (200, MAX_STATE))

        write_state(edge + b" ")
        status, _, body = request("GET", "/state.json")
        self.assertEqual(status, 503)
        self.assertIn(b"too large", body)

    def test_state_that_is_not_an_object(self):
        if PROFILE != "strict":
            self.skipTest("the check of the file is part of the strict profile")

        for text in ("", "[1]", "null", "<html></html>", "{"):
            write_state(text)
            status, _, body = request("GET", "/state.json")
            self.assertEqual(status, 503, repr(text))
            self.assertIn(b'"error"', body, repr(text))

    def test_other_methods_are_refused(self):
        for method in ("POST", "PUT", "DELETE", "PATCH", "OPTIONS"):
            for path in ("/", "/state.json", "/nothing"):
                status, headers, _ = request(method, path, body=b"x" if method != "OPTIONS" else None)
                self.assertEqual(status, 405, f"{method} {path}")

                # A "return" of 4xx in FreeUnit's router goes to its error
                # page, which carries no Allow header.
                if PROFILE == "strict":
                    self.assertEqual(headers.get("allow"), "GET, HEAD", f"{method} {path}")

    def test_head_has_no_body(self):
        for path in ("/", "/state.json", "/app.js"):
            status, headers, body = request("HEAD", path)
            self.assertEqual((status, body), (200, b""), path)
            self.assertIn("etag", headers, path)

    def test_other_paths_are_not_found(self):
        paths = ["/state.json/", "/STATE.JSON", "/app.js/", "/static/app.js", "/nothing"]

        if PROFILE == "strict":
            # The component matches the target as it is.  FreeUnit's router
            # decodes and normalises the path first, so these spellings reach
            # a listed route there.
            paths += ["//", "//state.json", "/state.json/..", "/../state.json",
                      "/%73tate.json", "/state.json%00"]

        for path in paths:
            status, _, _ = request("GET", path)
            self.assertEqual(status, 404, path)

    def test_markup_in_the_state_does_not_reach_the_page(self):
        _, _, page = request("GET", "/")
        hostile = '{"agents":[{"id":"<img src=x onerror=alert(1)>","status":"</script><script>alert(1)"}]}'
        write_state(hostile)

        status, headers, body = request("GET", "/state.json")
        self.assertEqual((status, body), (200, hostile.encode()))
        self.assertEqual(headers["content-type"], "application/json")
        self.assertEqual(headers["x-content-type-options"], "nosniff")
        self.assertEqual(request("GET", "/")[2], page, "the page does not depend on the state")


if __name__ == "__main__":
    unittest.main()
