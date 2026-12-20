"""Regression tests without access to the visible desktop."""
import copy
import json
from pathlib import Path
import runpy
import sys
import unittest

adapter = runpy.run_path(str(Path(__file__).parents[1] / "mcp-portatil/workspace.py"))
prepare = adapter["prepare_request"]
compact = adapter["efficient_reply"]


@unittest.skipUnless(sys.platform == "linux", "Linux only")
class Efficiency(unittest.TestCase):
    def test_revision(self):
        for real in (True, False):
            name = "list_windows" if real else "workspace_list_windows"
            def query(title, **args):
                row = {"id": 1, "window_id": "x", "title": title, "pid": 42}
                result = {"structuredContent": {"windows": [row]}}
                compact(result, prepare(name, args, real), real)
                self.assertEqual(json.loads(result["content"][0]["text"]), result["structuredContent"])
                return result["structuredContent"]
            first = query("Editor")
            self.assertNotIn("pid", first["windows"][0])
            self.assertIn("pid", query("Editor", full_detail=True)["windows"][0])
            self.assertTrue(query("Editor", if_unchanged=first["revision"])["unchanged"])
            self.assertIn("windows", query("Other", if_unchanged=first["revision"]))

    def test_batch(self):
        args = {"steps": [{"tool": "get_app_state"}], "verify_title": "Editor"}
        options = prepare("run_batch", args, True)
        self.assertFalse(args["steps"][0]["args"]["include_screenshot"])
        self.assertEqual(args["steps"][1]["tool"], "list_windows")
        for title in ("Editor", "Other"):
            data = {"ok": True, "results": [{"ok": True}, {"ok": True, "result": {"windows": [{"title": title}]}}]}
            result = {"content": [{"type": "text", "text": json.dumps(data)}, {"type": "image"}]}
            compact(result, options, True)
            self.assertEqual(json.loads(result["content"][0]["text"])["title_found"], title == "Editor")
            self.assertEqual(result["content"][1]["type"], "image")
        failure = {"structuredContent": {"ok": False, "error": "stopped"}}
        original = copy.deepcopy(failure)
        compact(failure, options, True)
        self.assertEqual(original, failure)

    def test_explicit_options(self):
        args = {"tree_detail": "full", "include_screenshot": True}
        original = args.copy()
        prepare("get_app_state", args, True)
        self.assertEqual(original, args)
        with self.assertRaises(ValueError):
            prepare("run_batch", {"steps": [{"sleep_ms": 1}] * 100, "verify_title": "Test"}, True)


if __name__ == "__main__":
    unittest.main()
