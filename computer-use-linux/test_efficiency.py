"""Regression tests without access to the visible desktop."""
import copy
import json
import os
import tempfile
from unittest.mock import patch
from pathlib import Path
import runpy
import sys
import unittest
from threading import Event

adapter = runpy.run_path(str(Path(__file__).parents[1] / "mcp-portatil/workspace.py"))
prepare = adapter["prepare_request"]
compact = adapter["efficient_reply"]


@unittest.skipUnless(sys.platform == "linux", "Linux only")
class Efficiency(unittest.TestCase):
    def test_guard_exclusion_until_late_reply(self):
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, XDG_RUNTIME_DIR=root):
            first, second = (adapter["GuardChannel"](None) for _ in range(2))
            first.acquire(1)
            first.internal["outstanding"] = object()
            first.request = None
            first.release_if_idle()
            with self.assertRaises(ValueError):
                second.acquire(2)
            first.internal.clear()
            first.request = 1
            first.release_if_idle()
            with self.assertRaises(ValueError):
                second.acquire(2)
            first.request = None
            first.release_if_idle()
            second.acquire(2)
            second.request = None
            second.release_if_idle()

    def test_same_tree_fresh_snapshot(self):
        def query(prior=None, scope="a", **changes):
            args = {"window_id": 4, "if_unchanged": prior}
            options = prepare("get_app_state", args, True)
            self.assertNotIn("if_unchanged", args)
            state = dict(accessibility_tree=[{"index": 1, "name": "OK"}],
                         tree_scoped=True, snapshot_id="old")
            state.update(changes)
            result = {"structuredContent": state}
            compact(result, options, True, scope)
            return result["structuredContent"]
        rev = query()["revision"]
        self.assertEqual(query(rev, snapshot_id="new"),
                         {"revision": rev, "unchanged": True, "snapshot_id": "new"})
        for changed in (dict(scope="b"), dict(window_context={"focused": False}),
                        dict(accessibility_tree=[{"index": 2, "name": "OK"}]),
                        dict(accessibility_tree_partial=True), dict(accessibility_error="err")):
            self.assertIn("accessibility_tree", query(rev, **changed))

    def test_final_element(self):
        for case in ("late", "ambiguous", "focus", "cancel", "truncated", "missing"):
            calls = []
            cancel = Event()
            args = dict(guard_window_id=4, steps=[{"tool": "click"}],
                        expect_element={"name": "Done", "role": "label"})
            plan = prepare("run_batch", args, True)
            def call(name, params):
                if name == "list_windows":
                    return {"windows": [{"window_id": 4, "focused": not (
                        case == "focus" and "get_app_state" in calls)}]}, []
                calls.append(name)
                if name == "run_batch":
                    return {"ok": True, "results": [{"ok": True}]}, []
                if case == "cancel":
                    cancel.set()
                count = 2 if case == "ambiguous" else int(len(calls) > 2 or case != "late")
                if case == "missing":
                    count = 0
                return dict(tree_scoped=True, snapshot_id="new", accessibility_tree_truncated=case == "truncated", accessibility_tree=[
                    {"name": "Done", "role": "label"}] * count), []
            reply = adapter["guarded_batch"](args, plan, call, cancel, lambda: (0, 0))
            data = json.loads(reply["content"][0]["text"])
            self.assertEqual(data["ok"], case == "late")
            self.assertEqual(calls.count("run_batch"), 1)
            self.assertLessEqual(calls.count("get_app_state"), 6)
            self.assertEqual(data["completed_steps"], 1)
            if data["ok"]:
                self.assertEqual(data["snapshot_id"], "new")
                self.assertIn("element", data["results"][0]["verified"])

    def test_virtual_checkpoints(self):
        args = {"steps": [{"action": "click"}, {"action": "key"}], "check_titles": ["Save", ""]}
        prepare("workspace_batch", args, False)
        self.assertTrue(args["stop_on_error"])
        self.assertEqual([s["action"] for s in args["steps"]], ["click", "wait_window", "key"])
        for invalid in ({"check_titles": []}, {"check_titles": ["x"], "stop_on_error": False},
                        {"check_titles": ["x"], "verify_title": "y"}):
            with self.assertRaises(ValueError):
                prepare("workspace_batch", dict(steps=[{}], **invalid), False)

    def test_guarded_steps(self):
        for case in ("ok", "dialog", "focus", "pointer", "cancel", "native", "missing"):
            with self.subTest(case=case):
                actions = []
                cancel = Event()
                args = {"guard_window_id": 44, "steps": [{"tool": "press_key"}, {"tool": "click"}],
                        "check_titles": ["Editor", ""]}
                plan = prepare("run_batch", args, True)

                def call(name, params):
                    if name == "list_windows":
                        rows = [{"window_id": 44, "focused": not (actions and case == "focus"),
                                 "title": "Other" if case == "missing" else "Editor"}]
                        if actions and case == "dialog":
                            rows.append({"window_id": 45})
                        return {"windows": rows}, []
                    step = params["steps"][0]
                    self.assertEqual(step["args"]["window_id"], 44)
                    actions.append(step["tool"])
                    if case == "cancel":
                        cancel.set()
                    if case == "native":
                        raise ValueError("timeout")
                    return {"ok": True, "results": [{"ok": True}]}, []

                def pointer():
                    return (10 if actions and case == "pointer" else 0, 0)

                r = adapter["guarded_batch"](args, plan, call, cancel, pointer)
                data = json.loads(r["content"][0]["text"])
                self.assertEqual(data["ok"], case == "ok")
                self.assertEqual(actions, ["press_key", "click"] if case == "ok" else ["press_key"])
                self.assertEqual(data.get("effect_unknown", False), case == "native")

    def test_guard_preflight(self):
        for step in ({"tool": "click", "args": {"window_id": 4}}, {"tool": "activate_window"},
                     {"tool": "run_batch"}, {"sleep_ms": 500}):
            with self.assertRaises(ValueError):
                prepare("run_batch", {"guard_window_id": 1, "steps": [{"tool": "click"}, step]}, True)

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
