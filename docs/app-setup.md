# Publish your own GitHub App

AutoTunePackages does not provide a centrally hosted App. These steps let you run an App for your repositories or publish your own free App listing.

1. Fork or copy this repository into an account you control. Use a private scheduler repository if it will process private target repositories.
2. Register a GitHub App under your account. Grant repository Contents read/write, Pull requests read/write, and Metadata read. Store the App ID and PEM private key as Actions secrets `APP_ID` and `APP_PRIVATE_KEY` in your scheduler repository. Set `APP_ENABLED=true` as a repository variable. Run the App scheduler workflow manually once, then let it run weekly.
3. For private target repositories, set `ALLOW_PRIVATE=true` only in a private scheduler repository. Install your App on selected repositories. Repositories with `composer.json` and `composer.lock` are processed unless they contain `.github/autotune.json` with `{"enabled": false}`.
4. If you want a GitHub Marketplace App listing, deploy `app-worker/index.js` to a Cloudflare Worker or equivalent service. Create a KV namespace and copy `app-worker/wrangler.example.toml` to `app-worker/wrangler.toml`, replacing the namespace ID. Set Worker secrets `WEBHOOK_SECRET`, `ADMIN_TOKEN`, `APP_CLIENT_ID`, `APP_CLIENT_SECRET`, and `DOCS_URL`. Configure the App setup URL as `/auth/start`, callback as `/auth/callback`, App webhook URL as `/webhook`, and Marketplace purchase webhook to `/webhook` using the same secret.
5. For a Marketplace listing, set `MARKETPLACE_STATUS_URL` to the Worker `/status` URL, store `MARKETPLACE_ADMIN_TOKEN` as an Actions secret, and set `REQUIRE_MARKETPLACE=true`. Supply your own privacy policy, support contact, free pricing plan, screenshots, and listing description. Test purchase and cancellation events before submitting to GitHub.

Keep private keys and tokens out of Git history. The scheduler mints short-lived installation tokens scoped to each repository. GitHub Pages hosts static documentation only; it cannot run Composer jobs or receive webhooks.
