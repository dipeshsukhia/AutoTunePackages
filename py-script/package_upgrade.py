#!/usr/bin/env python3
"""Maintain direct Composer dependencies in GitHub repositories."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Iterable, Sequence

import requests
from git import Actor, GitCommandError, Repo


DEFAULT_BRANCH = "autotune/composer-updates"
REQUEST_TIMEOUT_SECONDS = 30
PR_TITLE = "[AutoTunePackages] Update Composer dependencies"


@dataclass(frozen=True)
class BotConfig:
    github_token: str = ""
    github_owner: str = ""
    repo_prefix: str = ""
    target_php: str | None = None
    setup_phpunit: bool = False
    package_replacements: dict[str, str] = field(default_factory=dict)
    run_tests: bool = False
    branch_name: str = DEFAULT_BRANCH
    repos: tuple[str, ...] = ()
    dry_run: bool = False


@dataclass
class CommandResult:
    args: list[str]
    returncode: int
    stdout: str
    stderr: str


class CommandError(RuntimeError):
    def __init__(self, result: CommandResult):
        super().__init__(f"Command failed ({result.returncode}): {' '.join(result.args)}")
        self.result = result


@dataclass
class CheckResult:
    name: str
    result: CommandResult

    @property
    def passed(self) -> bool:
        return self.result.returncode == 0


@dataclass
class RepositoryOutcome:
    repo_name: str
    changes: list[str] = field(default_factory=list)
    checks: list[CheckResult] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    pr_url: str | None = None
    pushed: bool = False

    @property
    def failed(self) -> bool:
        return bool(self.errors) or any(not check.passed for check in self.checks)


def run_command(
    args: Sequence[str],
    cwd: Path | str | None = None,
    *,
    allowed_returncodes: Iterable[int] = (0,),
    env: dict[str, str] | None = None,
) -> CommandResult:
    """Run a command without a shell, returning its captured output."""
    command = [str(argument) for argument in args]
    result = subprocess.run(
        command,
        cwd=str(cwd) if cwd is not None else None,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    command_result = CommandResult(command, result.returncode, result.stdout, result.stderr)
    if result.returncode not in set(allowed_returncodes):
        raise CommandError(command_result)
    return command_result


def truncate(text: str, limit: int = 2_000) -> str:
    """Keep PR diagnostics useful without exceeding GitHub's body limits."""
    text = text.strip()
    if len(text) <= limit:
        return text
    return f"{text[:limit]}\n… output truncated …"


def command_diagnostic(result: CommandResult) -> str:
    output = "\n".join(part for part in (result.stdout.strip(), result.stderr.strip()) if part)
    if not output:
        output = "No command output was captured."
    return f"`{' '.join(result.args)}` exited with {result.returncode}.\n\n```text\n{truncate(output)}\n```"


class PackageUpgrade:
    def __init__(self, config: BotConfig, session: requests.Session | None = None):
        self.config = config
        self.session = session or requests.Session()
        self.session.headers.update({"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"})
        if config.github_token:
            self.session.headers["Authorization"] = f"Bearer {config.github_token}"

    def github_request(self, method: str, path: str, **kwargs: Any) -> Any:
        response = self.session.request(
            method,
            f"https://api.github.com{path}",
            timeout=REQUEST_TIMEOUT_SECONDS,
            **kwargs,
        )
        if not response.ok:
            raise RuntimeError(
                f"GitHub API {method} {path} failed: {response.status_code} {response.text}"
            )
        if not response.content:
            return None
        return response.json()

    def github_graphql(self, query: str, variables: dict[str, Any]) -> dict[str, Any]:
        payload = self.github_request(
            "POST",
            "/graphql",
            json={"query": query, "variables": variables},
        )
        if payload.get("errors"):
            raise RuntimeError(f"GitHub GraphQL request failed: {payload['errors']}")
        return payload["data"]

    def get_github_repos_with_prefix(self) -> list[str]:
        if not self.config.github_owner:
            raise ValueError("--owner is required when --repos is not supplied")
        repos: list[str] = []
        page = 1
        while True:
            response = self.github_request(
                "GET",
                f"/users/{self.config.github_owner}/repos",
                params={"page": page, "per_page": 100, "type": "all"},
            )
            if not response:
                break
            repos.extend(
                repo["full_name"]
                for repo in response
                if repo["name"].startswith(self.config.repo_prefix) and not repo.get("archived", False)
            )
            page += 1
        return repos

    def full_name(self, repo_name: str) -> str:
        if "/" in repo_name:
            full_name = repo_name
        else:
            if not self.config.github_owner:
                raise ValueError(f"Repository {repo_name!r} needs an owner/name or --owner")
            full_name = f"{self.config.github_owner}/{repo_name}"
        if not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", full_name):
            raise ValueError(f"Invalid GitHub repository name: {full_name!r}")
        return full_name

    def clone_url(self, repo_name: str) -> str:
        """Return an unauthenticated URL so credentials never enter Git config."""
        return f"https://github.com/{self.full_name(repo_name)}.git"

    @contextmanager
    def git_auth_env(self) -> Iterable[dict[str, str]]:
        """Provide Git credentials through an ephemeral askpass helper.

        The helper reads GITHUB_TOKEN from its environment. It contains no token
        itself, and the token never appears in a remote URL or process argument.
        """
        file_descriptor, askpass_path = tempfile.mkstemp(prefix="auto-tune-git-askpass-", suffix=".sh")
        os.close(file_descriptor)
        Path(askpass_path).write_text(
            """#!/bin/sh
case "$1" in
  *Username*) printf '%s\\n' 'x-access-token' ;;
  *) printf '%s\\n' "$GITHUB_TOKEN" ;;
esac
""",
            encoding="utf-8",
        )
        os.chmod(askpass_path, 0o700)
        environment = os.environ.copy()
        environment.update(
            {
                "GIT_ASKPASS": askpass_path,
                "GIT_TERMINAL_PROMPT": "0",
                "GITHUB_TOKEN": self.config.github_token,
            }
        )
        try:
            yield environment
        finally:
            Path(askpass_path).unlink(missing_ok=True)

    def setup_repo(self, repo_name: str, repo_path: Path) -> Repo:
        print(f"Cloning {repo_name}…")
        with self.git_auth_env() as environment:
            repo = Repo.clone_from(self.clone_url(repo_name), repo_path, env=environment)
        repo.config_writer().set_value("user", "name", "AutoTunePackages").release()
        repo.config_writer().set_value("user", "email", "autotune@users.noreply.github.com").release()
        return repo

    @staticmethod
    def get_composer_data(repo_path: Path) -> dict[str, Any]:
        composer_file = repo_path / "composer.json"
        with composer_file.open(encoding="utf-8") as file:
            composer_data = json.load(file)
        if not isinstance(composer_data, dict):
            raise ValueError("composer.json must contain a JSON object")
        return composer_data

    @staticmethod
    def write_composer_data(repo_path: Path, composer_data: dict[str, Any]) -> None:
        composer_file = repo_path / "composer.json"
        with composer_file.open("w", encoding="utf-8") as file:
            json.dump(composer_data, file, indent=4)
            file.write("\n")

    @staticmethod
    def get_mapping(composer_data: dict[str, Any], key: str) -> dict[str, Any]:
        value = composer_data.setdefault(key, {})
        if not isinstance(value, dict):
            raise ValueError(f"composer.json {key!r} must be an object")
        return value

    def get_minor_updates(self, repo_path: Path) -> list[str]:
        result = run_command(
            ["composer", "outdated", "--direct", "--minor-only", "--format=json", "--no-interaction", "--no-plugins"],
            cwd=repo_path,
            allowed_returncodes=(0, 1),
        )
        try:
            outdated = json.loads(result.stdout or "{}")
        except json.JSONDecodeError as error:
            raise RuntimeError(f"Composer outdated did not return JSON: {error}") from error

        installed = outdated if isinstance(outdated, list) else outdated.get("installed", [])
        if not isinstance(installed, list):
            raise RuntimeError("Composer outdated JSON has an invalid installed list")
        return [
            package["name"]
            for package in installed
            if isinstance(package, dict) and isinstance(package.get("name"), str)
        ]

    def apply_composer_changes(self, repo_path: Path) -> tuple[list[str], set[str]]:
        """Apply only explicitly requested migrations."""
        if self.config.target_php and not re.fullmatch(r"[0-9]+\.[0-9]+", self.config.target_php):
            raise ValueError("target_php must be a PHP major.minor version such as 8.3")
        composer_data = self.get_composer_data(repo_path)
        changes: list[str] = []
        update_targets: set[str] = set()

        if self.config.target_php:
            required = self.get_mapping(composer_data, "require")
            php_requirement = f">={self.config.target_php}"
            if required.get("php") != php_requirement:
                required["php"] = php_requirement
                changes.append(f"Set the PHP requirement to `{php_requirement}`.")
            config = self.get_mapping(composer_data, "config")
            platform = self.get_mapping(config, "platform")
            platform_php = f"{self.config.target_php}.0"
            if platform.get("php") != platform_php:
                platform["php"] = platform_php
                changes.append(f"Set Composer platform PHP to `{platform_php}`.")

        required = self.get_mapping(composer_data, "require")
        required_dev = self.get_mapping(composer_data, "require-dev")
        for old_package, new_package in self.config.package_replacements.items():
            found = old_package in required or old_package in required_dev
            if not found:
                continue
            required.pop(old_package, None)
            required_dev.pop(old_package, None)
            if new_package not in required and new_package not in required_dev:
                raise ValueError(f"Replacement {new_package} needs a constraint in composer.json")
            update_targets.add(new_package)
            changes.append(f"Replaced `{old_package}` with `{new_package}`.")

        if self.config.setup_phpunit and "phpunit/phpunit" not in required and "phpunit/phpunit" not in required_dev:
            required_dev["phpunit/phpunit"] = "^11.0"
            update_targets.add("phpunit/phpunit")
            changes.append("Added PHPUnit 11 as a development dependency.")

        if self.config.setup_phpunit:
            scripts = self.get_mapping(composer_data, "scripts")
            if "test" not in scripts:
                scripts["test"] = "@php vendor/bin/phpunit"
                changes.append("Added the `composer test` script.")

        if changes:
            self.write_composer_data(repo_path, composer_data)

        if self.config.setup_phpunit:
            changes.extend(self.ensure_phpunit_scaffold(repo_path))
        return changes, update_targets

    @staticmethod
    def ensure_phpunit_scaffold(repo_path: Path) -> list[str]:
        changes: list[str] = []
        phpunit_xml = repo_path / "phpunit.xml"
        phpunit_xml_dist = repo_path / "phpunit.xml.dist"
        has_config = phpunit_xml.exists() or phpunit_xml_dist.exists()
        tests_dir = repo_path / "tests"
        has_test_suite = has_config or tests_dir.is_dir()

        if not has_config:
            phpunit_xml.write_text(
                """<?xml version=\"1.0\" encoding=\"UTF-8\"?>
<phpunit xmlns:xsi=\"http://www.w3.org/2001/XMLSchema-instance\"
         xsi:noNamespaceSchemaLocation=\"https://schema.phpunit.de/11.0/phpunit.xsd\"
         bootstrap=\"vendor/autoload.php\"
         colors=\"true\"
         failOnEmptyTestSuite=\"true\">
    <testsuites>
        <testsuite name=\"Application Test Suite\">
            <directory>tests</directory>
        </testsuite>
    </testsuites>
</phpunit>
""",
                encoding="utf-8",
            )
            changes.append("Added `phpunit.xml`.")

        if not has_test_suite:
            tests_dir.mkdir(parents=True, exist_ok=True)
            smoke_test = tests_dir / "SmokeTest.php"
            if not smoke_test.exists():
                smoke_test.write_text(
                    """<?php

declare(strict_types=1);

use PHPUnit\\Framework\\TestCase;

final class SmokeTest extends TestCase
{
    public function testPhpunitHarnessRuns(): void
    {
        self::assertTrue(true);
    }
}
""",
                    encoding="utf-8",
                )
                changes.append("Added a PHPUnit smoke test because no test suite was found.")
        return changes

    def update_dependencies(self, repo_path: Path, packages: Sequence[str]) -> CommandResult:
        unique_packages = list(dict.fromkeys(packages))
        if unique_packages:
            return run_command(
                [
                    "composer",
                    "update",
                    *unique_packages,
                    "--with-all-dependencies",
                    "--minimal-changes",
                    "--no-interaction",
                    "--prefer-dist",
                    "--no-progress",
                    "--no-scripts",
                    "--no-plugins",
                ],
                cwd=repo_path,
            )
        return run_command(
            ["composer", "update", "--lock", "--no-interaction", "--no-progress", "--no-scripts", "--no-plugins"],
            cwd=repo_path,
        )

    @staticmethod
    def run_check(name: str, args: Sequence[str], repo_path: Path) -> CheckResult:
        result = run_command(args, cwd=repo_path, allowed_returncodes=range(0, 256))
        return CheckResult(name, result)

    def verify_repository(self, repo_path: Path) -> list[CheckResult]:
        checks = [self.run_check(
            "Composer validation",
            ["composer", "validate", "--strict", "--no-interaction", "--no-plugins"], repo_path,
        )]
        lock_data = json.loads((repo_path / "composer.lock").read_text(encoding="utf-8"))
        if not isinstance(lock_data, dict):
            raise ValueError("composer.lock must contain a JSON object")
        if lock_data.get("packages") or lock_data.get("packages-dev"):
            checks.append(self.run_check(
                "Composer audit",
                ["composer", "audit", "--locked", "--format=json", "--no-interaction", "--no-plugins"], repo_path,
            ))
        checks.append(self.run_check(
            "Composer install",
            ["composer", "install", "--no-interaction", "--prefer-dist", "--no-progress", "--no-scripts", "--no-plugins"], repo_path,
        ))
        if self.config.run_tests:
            checks.append(self.run_check("Composer tests", ["composer", "test", "--no-interaction"], repo_path))
        return checks

    def php_compatibility_diagnostic(self, repo_path: Path) -> str:
        if not self.config.target_php:
            return "PHP migration was not requested."
        result = run_command(
            ["composer", "why-not", "php", self.config.target_php, "--tree", "--no-interaction"],
            cwd=repo_path,
            allowed_returncodes=range(0, 256),
        )
        output = "\n".join(part for part in (result.stdout.strip(), result.stderr.strip()) if part)
        if not output:
            return "Composer did not report a specific PHP compatibility blocker."
        return truncate(output)

    @staticmethod
    def has_changes(repo: Repo) -> bool:
        return repo.is_dirty(untracked_files=True)

    def checkout_upgrade_branch(self, repo: Repo) -> str:
        origin = repo.remote("origin")
        with self.git_auth_env() as environment:
            origin.fetch(env=environment)
        base_branch = repo.active_branch.name
        remote_branch_names = {reference.remote_head for reference in origin.refs}
        if self.config.branch_name in remote_branch_names:
            repo.git.checkout("-B", self.config.branch_name, f"origin/{self.config.branch_name}")
        else:
            repo.git.checkout("-b", self.config.branch_name)
        return base_branch

    def commit_changes(self, repo: Repo) -> None:
        author = Actor("AutoTunePackages", "autotune@users.noreply.github.com")
        repo.git.add(all=True)
        repo.index.commit("chore: update Composer dependencies", author=author, committer=author)

    def push_branch(self, repo: Repo) -> None:
        with self.git_auth_env() as environment:
            repo.git.push(
                "--set-upstream",
                "origin",
                f"{self.config.branch_name}:refs/heads/{self.config.branch_name}",
                env=environment,
            )

    def find_open_pull_request(self, repo_name: str) -> dict[str, Any] | None:
        pull_requests = self.github_request(
            "GET",
            f"/repos/{self.full_name(repo_name)}/pulls",
            params={"state": "open", "head": f"{self.full_name(repo_name).split('/')[0]}:{self.config.branch_name}"},
        )
        return pull_requests[0] if pull_requests else None

    def set_pull_request_draft_state(self, pull_request: dict[str, Any], draft: bool) -> None:
        if bool(pull_request.get("draft")) == draft:
            return
        mutation_name = "convertPullRequestToDraft" if draft else "markPullRequestReadyForReview"
        query = (
            "mutation($pullRequestId: ID!) { "
            f"{mutation_name}(input: {{pullRequestId: $pullRequestId}}) {{ "
            "pullRequest { id isDraft } } }"
        )
        self.github_graphql(query, {"pullRequestId": pull_request["node_id"]})

    def create_or_update_pull_request(
        self,
        repo_name: str,
        base_branch: str,
        body: str,
        draft: bool,
    ) -> str:
        existing = self.find_open_pull_request(repo_name)
        if existing:
            pull_request = self.github_request(
                "PATCH",
                f"/repos/{self.full_name(repo_name)}/pulls/{existing['number']}",
                json={"title": PR_TITLE, "body": body},
            )
        else:
            pull_request = self.github_request(
                "POST",
                f"/repos/{self.full_name(repo_name)}/pulls",
                json={
                    "title": PR_TITLE,
                    "body": body,
                    "head": self.config.branch_name,
                    "base": base_branch,
                    "draft": draft,
                },
            )
        self.set_pull_request_draft_state(pull_request, draft)
        return pull_request["html_url"]

    def build_pr_body(self, outcome: RepositoryOutcome, php_diagnostic: str | None = None) -> str:
        lines = [
            "## AutoTunePackages result",
            "",
            "- Direct dependency policy: minor and patch updates only; direct major upgrades are excluded.",
            "",
            "### Changes",
        ]
        if self.config.target_php:
            lines.insert(2, f"- PHP target: `{self.config.target_php}`")
        if outcome.changes:
            lines.extend(f"- {change}" for change in outcome.changes)
        else:
            lines.append("- No repository files changed.")
        lines.extend(["", "### Validation"])
        for check in outcome.checks:
            status = "passed" if check.passed else f"failed (exit {check.result.returncode})"
            lines.append(f"- {check.name}: **{status}**")
        if outcome.errors or any(not check.passed for check in outcome.checks):
            lines.extend(["", "### Issues"])
            lines.extend(f"- {error}" for error in outcome.errors)
            for check in outcome.checks:
                if not check.passed:
                    lines.extend(["", f"#### {check.name}", "", command_diagnostic(check.result)])
            if php_diagnostic:
                lines.extend(["", "#### PHP compatibility diagnostic", "", "```text", php_diagnostic, "```"])
        if outcome.failed:
            lines.extend(["", "This PR is a draft until every validation issue is resolved."])
        return "\n".join(lines)

    def process_repository(self, repo_name: str, work_dir: Path) -> RepositoryOutcome:
        outcome = RepositoryOutcome(repo_name)
        repo_path = work_dir / self.full_name(repo_name).replace("/", "--")
        original_config = self.config
        repo: Repo | None = None
        base_branch: str | None = None
        php_diagnostic: str | None = None

        try:
            repo = self.setup_repo(repo_name, repo_path)
            repository_config = repo_path / ".github" / "autotune.json"
            if repository_config.exists():
                settings = json.loads(repository_config.read_text(encoding="utf-8"))
                if not isinstance(settings, dict):
                    raise ValueError(".github/autotune.json must contain an object")
                if settings.get("enabled") is False:
                    print(f"{repo_name}: disabled by repository configuration.")
                    return outcome
                allowed = {"enabled", "target_php", "setup_phpunit", "package_replacements"}
                unknown = set(settings) - allowed
                if unknown:
                    raise ValueError(f"Unknown AutoTunePackages settings: {', '.join(sorted(unknown))}")
                if "enabled" in settings and not isinstance(settings["enabled"], bool):
                    raise ValueError("enabled must be a boolean")
                if "setup_phpunit" in settings and not isinstance(settings["setup_phpunit"], bool):
                    raise ValueError("setup_phpunit must be a boolean")
                if "target_php" in settings and settings["target_php"] is not None and not isinstance(settings["target_php"], str):
                    raise ValueError("target_php must be a string or null")
                replacements = settings.get("package_replacements", self.config.package_replacements)
                if not isinstance(replacements, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in replacements.items()):
                    raise ValueError("package_replacements must map package names to package names")
                self.config = replace(
                    self.config,
                    target_php=settings.get("target_php", self.config.target_php),
                    setup_phpunit=settings.get("setup_phpunit", self.config.setup_phpunit),
                    package_replacements=replacements,
                )
            if not (repo_path / "composer.json").is_file():
                print(f"{repo_name}: no composer.json; skipped.")
                return outcome
            if not (repo_path / "composer.lock").is_file():
                print(f"{repo_name}: no composer.lock; skipped to avoid adding a lock file.")
                return outcome
            base_branch = self.checkout_upgrade_branch(repo)
            minor_updates = self.get_minor_updates(repo_path)
            changes, extra_targets = self.apply_composer_changes(repo_path)
            outcome.changes.extend(changes)
            removed_packages = set(self.config.package_replacements)
            update_targets = [package for package in minor_updates if package not in removed_packages]
            update_targets.extend(sorted(extra_targets))

            if update_targets or changes:
                try:
                    self.update_dependencies(repo_path, update_targets)
                except CommandError as error:
                    outcome.errors.append(command_diagnostic(error.result))

            outcome.checks.extend(self.verify_repository(repo_path))
            if outcome.failed:
                if self.config.target_php:
                    php_diagnostic = self.php_compatibility_diagnostic(repo_path)

            if not self.has_changes(repo):
                if outcome.failed:
                    print(f"{repo_name}: checks failed, but there are no changes to publish.")
                else:
                    print(f"{repo_name}: already up to date.")
                return outcome

            if self.config.dry_run:
                print(f"{repo_name}: dry run complete; no branch or pull request was changed.")
                return outcome

            self.commit_changes(repo)
            self.push_branch(repo)
            outcome.pushed = True
            body = self.build_pr_body(outcome, php_diagnostic)
            outcome.pr_url = self.create_or_update_pull_request(
                repo_name,
                base_branch,
                body,
                draft=outcome.failed,
            )
            print(f"{repo_name}: pull request updated: {outcome.pr_url}")
        except (CommandError, GitCommandError, OSError, RuntimeError, ValueError) as error:
            outcome.errors.append(str(error))
            print(f"{repo_name}: {error}", file=sys.stderr)
        finally:
            self.config = original_config
            if repo_path.exists():
                shutil.rmtree(repo_path)
        return outcome

    def process_repos(self) -> list[RepositoryOutcome]:
        repos = list(self.config.repos) or self.get_github_repos_with_prefix()
        if not repos:
            print("No repositories matched the requested selection.")
            return []
        outcomes: list[RepositoryOutcome] = []
        with tempfile.TemporaryDirectory(prefix="auto-tune-packages-") as temporary_directory:
            work_dir = Path(temporary_directory)
            for repo_name in repos:
                outcomes.append(self.process_repository(repo_name, work_dir))
        return outcomes


def parse_repos(value: str) -> tuple[str, ...]:
    return tuple(repo.strip() for repo in value.split(",") if repo.strip())


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--owner", default=os.environ.get("GITHUB_REPOSITORY_OWNER", ""))
    parser.add_argument("--github-org", dest="owner", help=argparse.SUPPRESS)
    parser.add_argument("--repo-prefix", default="")
    parser.add_argument("--target-php", default=None)
    parser.add_argument("--setup-phpunit", action="store_true")
    parser.add_argument("--run-tests", action="store_true")
    parser.add_argument("--branch", default=DEFAULT_BRANCH)
    parser.add_argument("--repos", default="", help="Comma-separated repository names; defaults to all matching repositories.")
    parser.add_argument("--dry-run", action="store_true", help="Run checks without pushing a branch or changing a pull request.")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    if not args.repos and not args.owner:
        print("Provide --repos owner/name or --owner owner.", file=sys.stderr)
        return 2
    token = os.environ.get("GITHUB_TOKEN")
    if not token and not args.dry_run:
        print("GITHUB_TOKEN must be set.", file=sys.stderr)
        return 2
    config = BotConfig(
        github_token=token,
        github_owner=args.owner or "",
        repo_prefix=args.repo_prefix,
        target_php=args.target_php,
        setup_phpunit=args.setup_phpunit,
        run_tests=args.run_tests,
        branch_name=args.branch,
        repos=parse_repos(args.repos),
        dry_run=args.dry_run,
    )
    outcomes = PackageUpgrade(config).process_repos()
    failures = [outcome for outcome in outcomes if outcome.failed]
    print(f"Processed {len(outcomes)} repositories; {len(failures)} have validation or processing issues.")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
