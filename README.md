# AutoTunePackages

AutoTunePackages is a GitHub Actions bot that maintains Composer dependencies across PHP repositories. It targets repositories whose names start with `package-php-`, creates or updates one upgrade pull request per repository, and keeps failed upgrades as draft PRs with diagnostics.

## What the bot changes

- Sets the project PHP requirement to `>=8.3` and Composer's platform PHP to `8.3.0`.
- Updates direct dependencies only when Composer reports a minor or patch update. Major upgrades are deliberately excluded.
- Replaces `psi/unit-test` with `phpunit/phpunit`.
- Adds PHPUnit 11, `composer test`, `phpunit.xml`, and a minimal smoke test when a repository has no PHPUnit setup. Existing test scripts, PHPUnit configuration, and tests are preserved.
- Validates each result with `composer validate --strict`, `composer audit`, `composer install`, and `composer test`.

If any upgrade or validation step fails, the bot pushes its changes to the normal upgrade branch and creates or updates a draft PR. The PR body includes failed commands and a PHP compatibility diagnostic. Successful PRs are marked ready for review.

## Scope and safeguards

- Each repository uses the stable `AutoTunePackages_upgrade_packages` branch and has at most one open bot PR. Later runs update that same PR instead of creating duplicates.
- A dry run clones repositories and performs the Composer checks in temporary directories, but never pushes a branch or changes a pull request.
- Existing Composer constraints are not broadened for direct packages. The bot only selects Composer-reported minor and patch updates; major upgrades require a separate, manual PR.
- The bot does not modify application code to repair PHP 8.3 or dependency incompatibilities. Such problems are reported in a draft PR for maintainers to resolve.
- Existing PHPUnit files, test scripts, and PHPUnit configuration are never overwritten. The smoke test is created only when no test suite is found.

## Requirements and permissions

The workflow requires a `PAT_USER_DS` secret exposed as `GITHUB_TOKEN`. The token must be able to read the target repositories, push the `AutoTunePackages_upgrade_packages` branch, and create and update pull requests. The token is sent to Git and GitHub only through headers; it is never placed in the clone URL, Git remote, or command-line arguments.

The runner uses PHP 8.3, Composer 2, Python 3.11, `requests`, and GitPython.

## Running locally

```bash
python -m pip install requests GitPython
export GITHUB_TOKEN="your-token"
python py-script/package_upgrade.py --dry-run
```

Process selected repositories instead of all matching repositories:

```bash
python py-script/package_upgrade.py --repos package-php-queue,package-php-example
```

Useful options are `--github-org`, `--repo-prefix`, `--target-php`, `--branch`, and `--dry-run`. The default PHP target is `8.3`; changing it is an explicit operator decision.

## GitHub Actions

The workflow runs weekly on Sunday at 01:00 UTC and can also be started manually. Manual runs accept an optional comma-separated repository list and a dry-run switch. A concurrency lock prevents overlapping runs from updating the same bot branch.

## Demo Video

https://github.com/entrata/AutoTunePackages/assets/34036367/32367217-2e93-4eaa-862f-d75a06e63d0f
