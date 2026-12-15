"""No model, network, or third-party package needed."""
import csv
from contextlib import redirect_stdout
import io
import json
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
import run_local as runner


def mock_api(path, data=None):
    if path == "/api/tags":
        return {"models": [{"name": k, "digest": k + "012"} for k in ("one", "two")]}
    if path == "/api/show":
        return {"details": {"format": "gguf"}, "model_info": {"general.architecture": "example"},
                "capabilities": ["completion"]}
    assert path == "/api/chat"
    assert set(data) == {"model", "messages", "stream", "options"}
    assert not data["stream"] and len(data["messages"]) == 1
    msg = data["messages"][0]
    assert set(msg) == {"role", "content"} and msg["role"] == "user"
    prompt = msg["content"]
    if prompt == "q4":
        raise TimeoutError
    text = {"q1": " O\n" if data["model"] == "one" else "X", "q2": "?", "q3": "O입니다."}[prompt]
    return {"done": True, "message": {"content": text}}


class LocalTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.src = root / "in.jsonl"
        self.out = root / "answers.csv"
        self.folder = root / "answers.csv.logs"
        self.src.write_text("".join(json.dumps(dict(id=f"abc{i}", prompt=f"q{i}")) + "\n"
                                    for i in range(1, 5)), encoding="utf-8")
        self.args = ["--model-a", "one", "--model-b", "two", "--input", str(self.src),
                     "--output", str(self.out)]

    def run_cli(self, *opts):
        with redirect_stdout(io.StringIO()):
            runner.main(self.args + list(opts))

    def test_dry(self):
        with patch("run_local.local") as net:
            self.run_cli()
            net.assert_not_called()
        self.assertFalse(self.out.exists() or self.folder.exists())

    def test_answers(self):
        with patch("run_local.local", side_effect=mock_api):
            self.run_cli("--run")
            with self.assertRaises(ValueError):
                self.run_cli("--run")
        with self.out.open(encoding="utf-8", newline="") as f:
            self.assertEqual(list(csv.reader(f)), [["id","A","B"], ["abc1","O","X"], ["abc2","?","?"],
                                                   ["abc3","ERR","ERR"], ["abc4","NA","NA"]])
        raw = [json.loads(x) for x in (self.folder / "raw.jsonl").read_text("utf-8").splitlines()]
        self.assertEqual(len(raw), 8)
        self.assertNotEqual([r["id"] for r in raw[:4]], [r["id"] for r in raw[4:]])
        self.assertIn(" O\n", [r["content"] for r in raw])
        errors = (self.folder / "failures.jsonl").read_text("utf-8")
        self.assertEqual(len(errors.splitlines()), 4)
        self.assertNotIn("O입니다.", errors)

    def test_limit(self):
        with patch("run_local.local", side_effect=mock_api):
            self.run_cli("--run", "--limit", "2")
        self.assertEqual(len(self.out.read_text("utf-8").splitlines()), 3)

    def test_cloud_and_alias(self):
        for value in ("one:cloud", "a:8b-cloud", "a:remote", "https://a", "two"):
            with self.assertRaises(ValueError):
                self.run_cli("--model-a", value)
        tags = mock_api("/api/tags")
        show = mock_api("/api/show")
        for info in (dict(show, remote_model="cloud"), dict(show, remote_host="https://example.org")):
            with patch("run_local.local", side_effect=[tags, info]), self.assertRaises(ValueError):
                self.run_cli("--run")
        tags["models"][1]["digest"] = tags["models"][0]["digest"]
        with patch("run_local.local", side_effect=[tags, show, show]), self.assertRaises(ValueError):
            self.run_cli("--run")
        self.assertFalse(self.folder.exists())

    def test_bad_input(self):
        for line in ('{"id":"abc1","prompt":"duplicate"}', '{"id":"k","prompt":"q","y":"O"}'):
            with self.src.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
            with patch("run_local.local") as net, self.assertRaises(ValueError):
                self.run_cli("--run")
            net.assert_not_called()
            self.src.write_text("", encoding="utf-8")

    def test_redirect_denied(self):
        with patch("run_local.http.client.HTTPConnection") as conn:
            conn.return_value.getresponse.return_value.status = 307
            with self.assertRaises(OSError):
                runner.local("/api/tags")
            conn.assert_called_once_with("127.0.0.1", 11434, timeout=180)
            conn.return_value.request.assert_called_once()
            conn.return_value.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
