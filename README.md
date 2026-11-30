# AutoTunePackages

AutoTunePackages opens one pull request per repository for direct Composer dependency minor and patch updates. It works with GitHub user and organization repositories that commit both `composer.json` and `composer.lock`. The default policy does **not** change PHP requirements, install PHPUnit, or run project scripts and plugins.

## Choose how to run it

- **GitHub Action:** add the [example workflow](docs/example-workflow.yml) to a Composer repository. Give its `GITHUB_TOKEN` `contents: write` and `pull-requests: write` permissions. This is the easiest self-run option.
- **Container package:** run the CLI from the published [GitHub Container Registry package](https://github.com/dipeshsukhia?tab=packages), with PHP 8.3 and Composer included.
- **Command line:** run the updater locally or from your own automation against selected repositories.
- **Self-hosted GitHub App:** register your own App and run the [App scheduler](py-script/app_scheduler.py) in your own repository. Install it on repositories you control; `.github/autotune.json` with `{"enabled": false}` opts a repository out. This option can process private repositories when run from a private workflow.

[Documentation](https://dipeshsukhia.github.io/AutoTunePackages/) · [Issues](https://github.com/dipeshsukhia/AutoTunePackages/issues) · [Discussions](https://github.com/dipeshsukhia/AutoTunePackages/discussions) · Support: dipesh.sukhia@gmail.com

## Quick start: Action

```yaml
name: Composer updates
on:
  workflow_dispatch:
  schedule:
    - cron: '17 2 * * SUN'
permissions:
  contents: write
  pull-requests: write
jobs:
  update:
    runs-on: ubuntu-latest
    steps:
      - uses: dipeshsukhia/AutoTunePackages@v1
        with:
          github-token: ${{ secrets.GITHUB_TOKEN }}
```

Set the Action's `php-version` input when your project needs a runtime other than 8.3; this does not change the project's PHP constraint.

## Container package

The [public container package](https://github.com/dipeshsukhia/AutoTunePackages/pkgs/container/autotunepackages) is published as `ghcr.io/dipeshsukhia/autotunepackages`. Run a dry run with a token already set in your shell:

```bash
docker run --rm -e GITHUB_TOKEN ghcr.io/dipeshsukhia/autotunepackages:latest --repos owner/repository --dry-run
```

Remove `--dry-run` to publish an upgrade PR. The image runs PHP 8.3; use the Action with its `php-version` input for projects needing a different PHP runtime. GitHub Container Registry packages are separate from the GitHub Action Marketplace listing.

## Command line

Install Python 3.11+, PHP and Composer 2, then:

```bash
python3 -m pip install -r requirements.txt
GITHUB_TOKEN=your_token python3 py-script/package_upgrade.py --repos owner/repository --dry-run
```

Remove `--dry-run` to push a branch and PR. The token needs access to the selected repository, including contents and pull request write permissions. `--owner owner` plus `--repo-prefix prefix` discovers public repositories; `--repos owner/name,other/name` selects exact repositories. Optional `--target-php 8.3` and `--setup-phpunit` enable migrations. `--run-tests` runs repository code and should be used only for trusted projects.

## Repository configuration

Create `.github/autotune.json` in a target repository if you want to override defaults:

```json
{
  "enabled": true,
  "target_php": null,
  "setup_phpunit": false,
  "package_replacements": {}
}
```

For a replacement, add the new package with its desired constraint to `composer.json`, then map the old package to the new package in `package_replacements`. A missing constraint is reported as an error. Remove the config file to return to defaults.

## Safety and status

AutoTunePackages uses a stable `autotune/composer-updates` branch and updates an existing open PR. Failed validation produces a draft PR with diagnostics. Dry runs do not push. The App scheduler handles public repositories by default; set `ALLOW_PRIVATE=true` only in a private scheduler repository. Composer operations use `--no-scripts` and `--no-plugins`, and the App scheduler does not run `composer test`.

There is no centrally hosted AutoTunePackages App. Users who want App installation create and operate their own instance using the [self-hosting guide](docs/self-hosting.md). The optional [webhook worker](app-worker/index.js) supports a user-operated Marketplace listing.

The project is MIT licensed. The original Entrata copyright notice is retained in [LICENSE](LICENSE). See [SECURITY.md](SECURITY.md) for reporting security issues.
