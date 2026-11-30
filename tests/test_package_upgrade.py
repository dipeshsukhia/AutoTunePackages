import importlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from git import Actor, Repo


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "py-script"))
upgrade = importlib.import_module("package_upgrade")


class PackageUpgradeTestCase(unittest.TestCase):
    def setUp(self):
        self.config = upgrade.BotConfig(github_token="not-a-real-token", github_owner="example", repos=("example/project",))
        self.bot = upgrade.PackageUpgrade(self.config)

    def write_composer(self, directory, composer_data):
        (directory / "composer.json").write_text(json.dumps(composer_data), encoding="utf-8")

    def test_run_command_uses_argument_list_without_a_shell(self):
        completed = subprocess.CompletedProcess(["composer", "update"], 0, "ok", "")
        with mock.patch.object(upgrade.subprocess, "run", return_value=completed) as run:
            result = upgrade.run_command(["composer", "update"], cwd=Path("/tmp"))

        self.assertEqual(["composer", "update"], result.args)
        self.assertEqual(["composer", "update"], run.call_args.args[0])
        self.assertFalse(run.call_args.kwargs["check"])
        self.assertNotIn("shell", run.call_args.kwargs)

    def test_get_minor_updates_reads_composer_json(self):
        composer_output = json.dumps(
            {"installed": [{"name": "vendor/patch"}, {"name": "vendor/minor"}]}
        )
        with mock.patch.object(
            upgrade,
            "run_command",
            return_value=upgrade.CommandResult(["composer", "outdated"], 1, composer_output, ""),
        ) as command:
            packages = self.bot.get_minor_updates(Path("/tmp/project"))

        self.assertEqual(["vendor/patch", "vendor/minor"], packages)
        self.assertIn("--minor-only", command.call_args.args[0])
        self.assertIn("--direct", command.call_args.args[0])

    def test_get_minor_updates_accepts_composer_list_output(self):
        with mock.patch.object(
            upgrade, "run_command",
            return_value=upgrade.CommandResult(["composer", "outdated"], 0, '[{"name":"vendor/patch"}]', ""),
        ):
            self.assertEqual(["vendor/patch"], self.bot.get_minor_updates(Path("/tmp/project")))

    def test_apply_composer_changes_migrates_php_and_adds_phpunit_scaffold(self):
        self.bot = upgrade.PackageUpgrade(upgrade.BotConfig(
            github_token="not-a-real-token", github_owner="example",
            target_php="8.3", setup_phpunit=True,
            package_replacements={"psi/unit-test": "phpunit/phpunit"},
        ))
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo_path = Path(temporary_directory)
            self.write_composer(
                repo_path,
                {
                    "require": {"php": "^8.1", "vendor/runtime": "^2.4"},
                    "require-dev": {"psi/unit-test": "^1.0", "phpunit/phpunit": "^11.0"},
                },
            )

            changes, update_targets = self.bot.apply_composer_changes(repo_path)
            composer_data = json.loads((repo_path / "composer.json").read_text(encoding="utf-8"))

            self.assertEqual(">=8.3", composer_data["require"]["php"])
            self.assertEqual("8.3.0", composer_data["config"]["platform"]["php"])
            self.assertNotIn("psi/unit-test", composer_data["require-dev"])
            self.assertEqual("^11.0", composer_data["require-dev"]["phpunit/phpunit"])
            self.assertEqual("@php vendor/bin/phpunit", composer_data["scripts"]["test"])
            self.assertIn("phpunit/phpunit", update_targets)
            self.assertTrue((repo_path / "phpunit.xml").exists())
            smoke_test = repo_path / "tests" / "SmokeTest.php"
            self.assertIn("testPhpunitHarnessRuns", smoke_test.read_text(encoding="utf-8"))
            self.assertTrue(any("PHP requirement" in change for change in changes))

    def test_default_policy_does_not_change_php_or_test_setup(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo_path = Path(temporary_directory)
            original = {"require": {"php": "^8.1", "vendor/runtime": "^2.4"}}
            self.write_composer(repo_path, original)
            changes, targets = self.bot.apply_composer_changes(repo_path)
            self.assertEqual([], changes)
            self.assertEqual(set(), targets)
            self.assertEqual(original, json.loads((repo_path / "composer.json").read_text()))
            self.assertFalse((repo_path / "phpunit.xml").exists())

    def test_full_name_accepts_user_and_organization_repositories(self):
        self.assertEqual("another/project", self.bot.full_name("another/project"))
        self.assertEqual("example/project", self.bot.full_name("project"))
        with self.assertRaises(ValueError):
            self.bot.full_name("../project")

    def test_repository_can_opt_out_before_any_composer_command(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            work_dir = Path(temporary_directory)
            repo_path = work_dir / "example--project"
            (repo_path / ".github").mkdir(parents=True)
            (repo_path / ".github" / "autotune.json").write_text('{"enabled": false}')
            with mock.patch.object(self.bot, "setup_repo"), mock.patch.object(self.bot, "checkout_upgrade_branch") as checkout:
                outcome = self.bot.process_repository("example/project", work_dir)
            self.assertFalse(outcome.failed)
            checkout.assert_not_called()

    def test_repository_without_lock_is_skipped(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            work_dir = Path(temporary_directory)
            repo_path = work_dir / "example--project"
            repo_path.mkdir()
            self.write_composer(repo_path, {"require": {"php": "^8.3"}})
            with mock.patch.object(self.bot, "setup_repo"), mock.patch.object(self.bot, "checkout_upgrade_branch") as checkout:
                outcome = self.bot.process_repository("example/project", work_dir)
            self.assertFalse(outcome.failed)
            checkout.assert_not_called()

    def test_invalid_php_target_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo_path = Path(temporary_directory)
            self.write_composer(repo_path, {"require": {"php": "^8.1"}})
            bot = upgrade.PackageUpgrade(upgrade.BotConfig(target_php="8.3.1"))
            with self.assertRaisesRegex(ValueError, "major.minor"):
                bot.apply_composer_changes(repo_path)

    def test_existing_tests_and_config_are_preserved(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo_path = Path(temporary_directory)
            self.write_composer(
                repo_path,
                {
                    "require": {"php": "^8.3"},
                    "require-dev": {"phpunit/phpunit": "^10.0"},
                    "scripts": {"test": "vendor/bin/phpunit --configuration custom.xml"},
                },
            )
            (repo_path / "phpunit.xml").write_text("<phpunit/>", encoding="utf-8")
            (repo_path / "tests").mkdir()
            existing_test = repo_path / "tests" / "ExistingTest.php"
            existing_test.write_text("<?php // existing", encoding="utf-8")

            self.bot.apply_composer_changes(repo_path)
            composer_data = json.loads((repo_path / "composer.json").read_text(encoding="utf-8"))

            self.assertEqual("vendor/bin/phpunit --configuration custom.xml", composer_data["scripts"]["test"])
            self.assertEqual("<phpunit/>", (repo_path / "phpunit.xml").read_text(encoding="utf-8"))
            self.assertFalse((repo_path / "tests" / "SmokeTest.php").exists())
            self.assertEqual("<?php // existing", existing_test.read_text(encoding="utf-8"))

    def test_dependency_update_is_limited_to_selected_direct_packages(self):
        expected = upgrade.CommandResult(["composer"], 0, "", "")
        with mock.patch.object(upgrade, "run_command", return_value=expected) as command:
            self.bot.update_dependencies(Path("/tmp/project"), ["vendor/a", "vendor/a", "vendor/b"])

        args = command.call_args.args[0]
        self.assertEqual(["composer", "update", "vendor/a", "vendor/b"], args[:4])
        self.assertIn("--with-all-dependencies", args)
        self.assertIn("--minimal-changes", args)
        self.assertIn("--no-scripts", args)
        self.assertIn("--no-plugins", args)
        self.assertNotIn("require", args)

    def test_clone_url_does_not_expose_the_token(self):
        clone_url = self.bot.clone_url("example/project")
        self.assertEqual("https://github.com/example/project.git", clone_url)
        self.assertNotIn(self.config.github_token, clone_url)

    def test_git_askpass_helper_does_not_store_the_token(self):
        with self.bot.git_auth_env() as environment:
            askpass_path = Path(environment["GIT_ASKPASS"])
            helper_contents = askpass_path.read_text(encoding="utf-8")

            self.assertTrue(askpass_path.exists())
            self.assertEqual("0", environment["GIT_TERMINAL_PROMPT"])
            self.assertIn('"$GITHUB_TOKEN"', helper_contents)
            self.assertNotIn(self.config.github_token, helper_contents)

        self.assertFalse(askpass_path.exists())

    def test_pull_request_state_uses_expected_graphql_mutations(self):
        pull_request = {"node_id": "PR_node", "draft": False}
        with mock.patch.object(self.bot, "github_graphql") as graphql:
            self.bot.set_pull_request_draft_state(pull_request, draft=True)
        self.assertIn("convertPullRequestToDraft", graphql.call_args.args[0])

        pull_request["draft"] = True
        with mock.patch.object(self.bot, "github_graphql") as graphql:
            self.bot.set_pull_request_draft_state(pull_request, draft=False)
        self.assertIn("markPullRequestReadyForReview", graphql.call_args.args[0])

    def test_failed_checks_are_reported_in_a_draft_pr_body(self):
        outcome = upgrade.RepositoryOutcome(
            "example/project",
            changes=["Set the PHP requirement to `>=8.3`."],
            checks=[
                upgrade.CheckResult(
                    "Composer validation",
                    upgrade.CommandResult(["composer", "validate"], 1, "", "invalid schema"),
                )
            ],
        )

        body = self.bot.build_pr_body(outcome, "vendor/package blocks PHP 8.3")

        self.assertTrue(outcome.failed)
        self.assertIn("This PR is a draft", body)
        self.assertIn("invalid schema", body)
        self.assertIn("vendor/package blocks PHP 8.3", body)

    def test_new_pull_request_is_created_as_draft_when_checks_fail(self):
        pull_request = {"node_id": "PR_node", "html_url": "https://example.test/pr/1", "draft": True}
        with mock.patch.object(self.bot, "find_open_pull_request", return_value=None), mock.patch.object(
            self.bot, "github_request", return_value=pull_request
        ) as request, mock.patch.object(self.bot, "set_pull_request_draft_state") as state:
            url = self.bot.create_or_update_pull_request(
                "example/project", "main", "failure details", draft=True
            )

        self.assertEqual("https://example.test/pr/1", url)
        self.assertEqual("POST", request.call_args.args[0])
        self.assertTrue(request.call_args.kwargs["json"]["draft"])
        state.assert_called_once_with(pull_request, True)


class GitBranchIntegrationTestCase(unittest.TestCase):
    def create_seeded_remote(self, root):
        remote_path = root / "remote.git"
        Repo.init(remote_path, bare=True)
        source_path = root / "source"
        source = Repo.init(source_path)
        (source_path / "README.md").write_text("seed\n", encoding="utf-8")
        source.git.add(all=True)
        author = Actor("Test User", "test@example.com")
        source.index.commit("seed", author=author, committer=author)
        source.create_remote("origin", str(remote_path))
        default_branch = source.active_branch.name
        source.git.push("--set-upstream", "origin", default_branch)
        return remote_path, source, default_branch

    def test_checkout_reuses_an_existing_remote_upgrade_branch(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            remote_path, source, default_branch = self.create_seeded_remote(root)
            source.git.checkout("-b", upgrade.DEFAULT_BRANCH)
            (Path(source.working_tree_dir) / "branch.txt").write_text("existing\n", encoding="utf-8")
            source.git.add(all=True)
            author = Actor("Test User", "test@example.com")
            source.index.commit("upgrade", author=author, committer=author)
            source.git.push("--set-upstream", "origin", upgrade.DEFAULT_BRANCH)

            clone = Repo.clone_from(str(remote_path), root / "clone")
            bot = upgrade.PackageUpgrade(upgrade.BotConfig(github_token="not-a-real-token"))
            base_branch = bot.checkout_upgrade_branch(clone)

            self.assertEqual(default_branch, base_branch)
            self.assertEqual(upgrade.DEFAULT_BRANCH, clone.active_branch.name)
            self.assertTrue((Path(clone.working_tree_dir) / "branch.txt").exists())

    def test_checkout_creates_a_new_upgrade_branch_from_default_branch(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            remote_path, _, default_branch = self.create_seeded_remote(root)
            clone = Repo.clone_from(str(remote_path), root / "clone")
            bot = upgrade.PackageUpgrade(upgrade.BotConfig(github_token="not-a-real-token"))

            base_branch = bot.checkout_upgrade_branch(clone)

            self.assertEqual(default_branch, base_branch)
            self.assertEqual(upgrade.DEFAULT_BRANCH, clone.active_branch.name)


if __name__ == "__main__":
    unittest.main()
