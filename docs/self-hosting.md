# Self-hosting the GitHub App

1. Fork or copy this repository to a repository you control. Use a private repository if processing private repositories.
2. Register a GitHub App under your account. Set installation visibility to any account. Grant repository **Contents: read and write**, **Pull requests: read and write**, and **Metadata: read**. Select only the repositories you want it to process.
3. Store the App ID as `APP_ID` and the PEM private key as `APP_PRIVATE_KEY` in repository Actions secrets. Set repository variable `APP_ENABLED=true`.
4. Enable GitHub Actions. The `AutoTunePackages App scheduler` workflow runs weekly and can be dispatched manually. Set `PHP_VERSION` to a runtime compatible with your target projects if 8.3 is unsuitable. Set `ALLOW_PRIVATE=true` only when the scheduler repository and its logs are private.
5. If publishing your own Marketplace listing, deploy `app-worker/index.js`, set `MARKETPLACE_STATUS_URL` and `MARKETPLACE_ADMIN_TOKEN`, and configure the Marketplace webhook as described in the [App setup guide](app-setup.md).

No personal access token is needed. The scheduler mints short-lived installation tokens. Keep the App private key out of your code and logs. The scheduler defaults to public repositories only, even when the App can read private repositories.
