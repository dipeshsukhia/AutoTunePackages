# Changelog

All notable changes to AutoTunePackages are documented in this file. Historical entries below are derived from the committed Git history. The repository has no version tags or published releases, so entries are grouped by commit date.

## [Unreleased]

## [1.1.0] - 2026-11-30

### Added

- A runnable GitHub Container Registry image with PHP 8.3, Composer 2, and the AutoTunePackages CLI.
- Automated container publishing for version tags.

## [1.0.0] - 2026-11-30

### Added

- General-purpose Composer update engine for user and organization repositories.
- Reusable GitHub Action, self-hosted App scheduler, optional webhook service, and GitHub Pages documentation.
- Repository opt-out and optional PHP/PHPUnit migrations.

### Changed

- Minor and patch dependency updates are the default; PHP and PHPUnit changes now require explicit configuration.
- Removed Entrata-specific repository, identity, credential, and workflow defaults from active code.
- Composer operations disable plugins and scripts by default.

### Removed

- Removed Entrata-branded demo assets from the working tree.

## Historical Entrata development

### Added

- PHP 8.3 migration for target repositories: the bot sets `require.php` to `>=8.3` and Composer platform PHP to `8.3.0`.
- PHPUnit 11 bootstrap for repositories without PHPUnit, including `composer test`, `phpunit.xml`, and a smoke test when no suite exists.
- Composer validation with `composer validate --strict`, `composer audit`, `composer install`, and `composer test`.
- Draft pull requests containing validation failures and PHP compatibility diagnostics.
- Workflow-dispatch inputs for selected repositories and dry-run execution.
- Automated Python unit and local-Git integration tests.

### Changed

- Direct dependencies are now selected only for Composer-reported minor and patch updates; direct major upgrades remain manual.
- The workflow now uses PHP 8.3, Composer 2, Python 3.11, and concurrency protection.
- The bot reuses one branch and one open pull request per target repository.
- GitHub authentication uses headers rather than token-bearing clone URLs or command-line arguments.
- Composer commands use safe argument lists instead of shell execution.

### Removed

- Removed the duplicate function-based `package_upgrade_fn.py` implementation.

## [2024-05-24]

### Added

- Added configurable package replacement support, including the `psi/unit-test` to `phpunit/phpunit` migration.
- Added an alternate function-based upgrade script alongside the class-based implementation.
- Added demo video and image assets to the project documentation.

### Changed

- Updated the package-upgrade script and GitHub Actions workflow configuration.
- Simplified the README and retained the demo video link.

## [2024-05-23]

### Added

- Added dynamic repository discovery using the configured organization and repository-name prefix.

### Changed

- Scheduled the upgrade workflow to run every Sunday.

## [2024-05-22]

### Changed

- Improved Composer package-upgrade handling, including minor dependency upgrade work.

## [2024-05-21]

### Added

- Added the initial GitHub Actions workflow and Python Composer package-upgrade script.
- Added repository cloning, branch creation, commits, pushes, and pull-request creation for automated dependency upgrades.

### Changed

- Iterated on Python script reliability, dependency-update behavior, and pull-request generation during the initial implementation.
