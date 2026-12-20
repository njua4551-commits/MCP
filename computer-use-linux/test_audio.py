"""Audio policy checks without changing desktop audio."""
import json
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch

workspace = runpy.run_path(str(Path(__file__).parents[1] / "mcp-portatil/workspace.py"))
adapt = workspace["adapt_call"]


@unittest.skipIf(workspace["WINDOWS"], "Linux only")
class Audio(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env = patch.dict("os.environ", XDG_RUNTIME_DIR=folder.name)
        env.start()
        self.addCleanup(env.stop)

    @patch("subprocess.check_output")
    def test_create_and_reuse(self, run):
        physical = {"name": "speakers"}
        silent = {"name": "linux_virtual", "properties": {"factory.name": "support.null-audio-sink"}}
        both = json.dumps([physical, silent])
        run.side_effect = [json.dumps([physical]), "42", both, both]
        args = {"command": ["player"], "env": [{"name": "LANG", "value": "es"},
                                              {"name": "PULSE_SINK", "value": "speakers"}]}
        adapt({"name": "workspace_launch_app", "arguments": args}, "scope")
        self.assertEqual(run.call_args_list[1].args[0][1:3], ["load-module", "module-null-sink"])
        env = {v["name"]: v["value"] for v in args["env"]}
        self.assertEqual(env["LANG"], "es")
        self.assertEqual(env["PULSE_SINK"], "linux_virtual")
        self.assertIn("node.dont-fallback = true", env["PIPEWIRE_PROPS"])
        steps = [{"action": "launch", "command": cmd} for cmd in ("player", ["player", "a b"])]
        adapt({"name": "workspace_batch", "arguments": {"steps": steps}}, "scope")
        for step in steps:
            self.assertIn("PULSE_SINK=linux_virtual", step["command"])
        self.assertEqual(steps[1]["command"][-1], "a b")
        self.assertEqual(run.call_count, 4)

    @patch("subprocess.check_output")
    def test_no_audio(self, run):
        run.side_effect = [FileNotFoundError(), '[{"name":"linux_virtual","driver":"alsa"}]']
        for _ in range(2):
            self.assertEqual(workspace["virtual_audio"]()["PULSE_SERVER"], "unix:/dev/null")

    @patch("subprocess.check_output")
    def test_dry_run(self, run):
        adapt({"name": "workspace_launch_app", "arguments": {"dry_run": True}}, "scope")
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
