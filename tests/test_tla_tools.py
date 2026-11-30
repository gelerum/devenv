"""Integration checks for the TLA+ tools installed in the devenv image."""

import json
import queue
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest


SPEC = "---- MODULE Spec ----\nEXTENDS Support\nAnswer==Double(21)\n====\n"
SUPPORT = "---- MODULE Support ----\nEXTENDS Naturals\n\\* Double a number.\nDouble(n)==n+n\n====\n"


def receive(stream, messages):
    while header := stream.readline():
        size = int(header.split(b":", 1)[1])
        while (header := stream.readline()) and header != b"\r\n":
            pass
        if not header:
            return
        messages.put(json.loads(stream.read(size)))


@unittest.skipUnless(all(shutil.which(x) for x in ("tla-fmt", "tla-lint", "tla-lsp")),
                     "devenv TLA+ tools are not installed")
class TlaToolsTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.project = self.root / "spec directory"
        self.project.mkdir()
        self.spec = self.project / "Spec.tla"
        self.spec.write_text(SPEC)
        self.support = self.project / "Support.tla"
        self.support.write_text(SUPPORT)

    def test_format_buffer_and_lint_nested_spec(self):
        result = subprocess.run(
            ["tla-fmt", "--stdin", str(self.spec)], input=SPEC, text=True,
            check=True, capture_output=True, timeout=15,
        )
        self.assertIn("Answer == Double(21)", result.stdout)
        self.assertEqual(self.spec.read_text(), SPEC)
        self.spec.write_text(result.stdout)
        for reference, success in (("Double(21)", True), ("Missing(21)", False)):
            self.spec.write_text(f"---- MODULE Spec ----\nEXTENDS Support\nAnswer == {reference}\n====\n")
            result = subprocess.run(["tla-lint", str(self.spec.relative_to(self.root))], cwd=self.root,
                                    capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)

    def test_lsp_diagnostics_and_definition_across_modules(self):
        # The server's working directory is not the module directory.
        proc = subprocess.Popen(["tla-lsp"], cwd=self.root, stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        messages = queue.Queue()
        reader = Thread(target=receive, args=(proc.stdout, messages), daemon=True)
        reader.start()

        def stop():
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=5)
            reader.join(timeout=5)
            proc.stdin.close()
            proc.stdout.close()

        self.addCleanup(stop)

        def send(method, params=None, id=None):
            data = {"jsonrpc": "2.0", "method": method}
            if params is not None:
                data["params"] = params
            if id is not None:
                data["id"] = id
            body = json.dumps(data).encode()
            proc.stdin.write(f"Content-Length: {len(body)}\r\n\r\n".encode() + body)
            proc.stdin.flush()

        uri = self.spec.as_uri()
        send("initialize", {"processId": None, "rootUri": self.root.as_uri(), "capabilities": {}}, id=1)
        self.assertTrue(messages.get(timeout=15)["result"]["capabilities"]["definitionProvider"])
        send("initialized", {})
        send("textDocument/didOpen", {"textDocument": {
            "uri": uri, "languageId": "tla", "version": 1, "text": SPEC,
        }})
        self.assertEqual(messages.get(timeout=15)["params"]["diagnostics"], [])
        send("textDocument/definition", {"textDocument": {"uri": uri},
                                        "position": {"line": 2, "character": 8}}, id=2)
        location = messages.get(timeout=15)["result"]
        self.assertEqual(location["uri"], self.support.as_uri())
        self.assertEqual(location["range"]["start"]["line"], 3)
        send("textDocument/hover", {"textDocument": {"uri": uri},
                                   "position": {"line": 2, "character": 8}}, id=4)
        self.assertIn("Double a number", messages.get(timeout=15)["result"]["contents"]["value"])
        self.spec.write_text(SPEC.replace("Double", "Missing"))
        send("textDocument/didSave", {"textDocument": {"uri": uri}})
        diagnostics = messages.get(timeout=15)["params"]["diagnostics"]
        self.assertTrue(any("Missing" in diagnostic["message"] for diagnostic in diagnostics), diagnostics)
        send("shutdown", id=3)
        self.assertIsNone(messages.get(timeout=15)["result"])
        send("exit")
        self.assertEqual(proc.wait(timeout=15), 0)
