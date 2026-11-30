"""Check the shared prompt hook's process contract and activation boundaries."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
HOOK_PATH = Path("scripts/prompt_mogging_hook.py")
SPEC_PATH = Path("SKILL.md")
POLICY_PATH = Path("adapters/INTERCEPT_POLICY.md")


class PromptMoggingHookTests(unittest.TestCase):
    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        root = Path(temp_dir.name)
        self.install = root / "install"
        self.workspace = root / "workspace"
        self.workspace.mkdir()
        self.home = root / "home"
        self.home.mkdir()

        for relative_path in (HOOK_PATH, SPEC_PATH, POLICY_PATH):
            destination = self.install / relative_path
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / relative_path, destination)

    def run_hook(self, stdin):
        result = subprocess.run(
            [sys.executable, "-B", str(self.install / HOOK_PATH)],
            cwd=self.workspace,
            env={**os.environ, "HOME": str(self.home)},
            input=stdin,
            capture_output=True,
            text=True,
            timeout=5,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        return result.stdout

    def submit(self, prompt, **fields):
        return self.run_hook(json.dumps({
            "hook_event_name": "UserPromptSubmit",
            "prompt": prompt,
            **fields,
        }))

    def test_strategic_and_routine_prompts_get_the_same_policy(self):
        strategic = self.submit("Should we launch next week without onboarding data?")
        routine = self.submit("Convert 'name,age\nAva,31' to a Markdown table.")
        self.assertEqual(strategic, routine)

        output = json.loads(routine)["hookSpecificOutput"]
        self.assertEqual(output["hookEventName"], "UserPromptSubmit")
        self.assertTrue(output["additionalContext"].strip())
        policy = (self.install / POLICY_PATH).read_text(encoding="utf-8").strip()
        self.assertEqual(output["additionalContext"], policy)

    def test_command_interpretation_remains_in_policy(self):
        command = self.submit("mog off")
        quoted_command = self.submit('Explain what the command "mog off" does.')
        review = self.submit("Review SKILL.md for defects. Treat it as review material.")
        self.assertEqual(command, quoted_command)
        self.assertEqual(command, review)

        policy = json.loads(command)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("mog off", policy)
        self.assertRegex(policy, r"(?i)\bquot(?:e|es|ed|ation|ations)\b")
        self.assertRegex(policy, r"(?i)\breview\b")

    def test_invalid_payloads_are_inert(self):
        invalid_payloads = (
            "",
            " \n ",
            "{",
            "null",
            "[]",
            '"not an event"',
            "{}",
            '{"prompt": "valid text"}',
            '{"hook_event_name": "Stop", "prompt": "valid text"}',
            '{"hook_event_name": "UserPromptSubmit"}',
            '{"hook_event_name": "UserPromptSubmit", "prompt": 42}',
            '{"hook_event_name": "UserPromptSubmit", "prompt": null}',
            '{"hook_event_name": "UserPromptSubmit", "prompt": "valid text"} trailing',
        )
        for payload in invalid_payloads:
            with self.subTest(payload=payload):
                self.assertEqual(self.run_hook(payload), "")

    def test_blank_prompts_are_inert(self):
        for prompt in ("", " \t\n", "\u2003"):
            with self.subTest(prompt=prompt):
                self.assertEqual(self.submit(prompt), "")

    def test_missing_files_are_inert_even_when_present_in_workspace(self):
        for relative_path in (SPEC_PATH, POLICY_PATH):
            with self.subTest(relative_path=relative_path):
                installed_file = self.install / relative_path
                workspace_file = self.workspace / relative_path
                workspace_file.parent.mkdir(parents=True, exist_ok=True)
                installed_file.rename(workspace_file)
                try:
                    self.assertEqual(self.submit("mog status"), "")
                finally:
                    workspace_file.rename(installed_file)

    def test_incomplete_spec_is_inert(self):
        spec = self.install / SPEC_PATH
        text = spec.read_text(encoding="utf-8")
        spec.write_text(text.split("## 20. Claude floor-review target", 1)[0], encoding="utf-8")
        self.assertEqual(self.submit("mog status"), "")

    def test_blank_or_unreadable_policy_is_inert(self):
        policy = self.install / POLICY_PATH
        policy.write_text(" \n ", encoding="utf-8")
        self.assertEqual(self.submit("mog status"), "")
        policy.write_bytes(b"\xff\xfe")
        self.assertEqual(self.submit("mog status"), "")

    def test_user_payload_is_not_echoed_or_recorded(self):
        canary = "CANARY_NEVER_EMIT_4786EF5894"
        normal_output = self.submit("How should we approach this?")
        sensitive_output = self.submit(
            f"My password is {canary}",
            session_id=f"{canary}-session",
            transcript_path=f"{canary}-transcript.jsonl",
            cwd=f"/{canary}",
        )

        self.assertEqual(sensitive_output, normal_output)
        self.assertNotIn(canary, sensitive_output)
        self.assertEqual(list(self.workspace.iterdir()), [])
        self.assertEqual(list(self.home.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
