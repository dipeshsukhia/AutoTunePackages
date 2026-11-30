#!/usr/bin/env python3
"""Run AutoTunePackages for public repositories installed on the GitHub App."""

from __future__ import annotations

import os
import sys
import time
from typing import Any, Iterator

import jwt
import requests
from requests.auth import AuthBase

from package_upgrade import BotConfig, PackageUpgrade

API = "https://api.github.com"
TIMEOUT = 30


def app_jwt(app_id: str, private_key: str) -> str:
    now = int(time.time())
    return jwt.encode({"iat": now - 60, "exp": now + 540, "iss": app_id}, private_key, algorithm="RS256")


class AppAuth(AuthBase):
    def __init__(self, app_id: str, private_key: str):
        self.app_id = app_id
        self.private_key = private_key

    def __call__(self, request: requests.PreparedRequest) -> requests.PreparedRequest:
        request.headers["Authorization"] = f"Bearer {app_jwt(self.app_id, self.private_key)}"
        return request


def api(session: requests.Session, method: str, path: str, **kwargs: Any) -> Any:
    response = session.request(method, f"{API}{path}", timeout=TIMEOUT, **kwargs)
    response.raise_for_status()
    return response.json() if response.content else None


def pages(session: requests.Session, path: str, key: str | None = None) -> Iterator[dict[str, Any]]:
    page = 1
    while True:
        payload = api(session, "GET", path, params={"per_page": 100, "page": page})
        batch = payload[key] if key else payload
        if not batch:
            return
        yield from batch
        if len(batch) < 100:
            return
        page += 1


def marketplace_enabled(account_id: int, url: str, admin_token: str) -> bool:
    if not url:
        return True
    if not admin_token:
        raise RuntimeError("MARKETPLACE_ADMIN_TOKEN is required when MARKETPLACE_STATUS_URL is set")
    response = requests.get(
        f"{url.rstrip('/')}/{account_id}",
        headers={"Authorization": f"Bearer {admin_token}"}, timeout=TIMEOUT,
    )
    response.raise_for_status()
    return bool(response.json()["enabled"])


def run() -> int:
    app_id = os.environ.get("APP_ID", "")
    private_key = os.environ.pop("APP_PRIVATE_KEY", "")
    marketplace_url = os.environ.get("MARKETPLACE_STATUS_URL", "")
    marketplace_token = os.environ.pop("MARKETPLACE_ADMIN_TOKEN", "")
    if os.environ.get("REQUIRE_MARKETPLACE") == "true" and (not marketplace_url or not marketplace_token):
        print("Marketplace status endpoint and token are required", file=sys.stderr)
        return 2
    if not app_id or not private_key:
        print("APP_ID and APP_PRIVATE_KEY are required", file=sys.stderr)
        return 2
    session = requests.Session()
    session.auth = AppAuth(app_id, private_key)
    session.headers.update({
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    })
    failures = 0
    processed = 0
    for installation in pages(session, "/app/installations"):
        if installation.get("suspended_at"):
            continue
        account_id = installation["account"]["id"]
        if not marketplace_enabled(account_id, marketplace_url, marketplace_token):
            continue
        installation_id = installation["id"]
        discovery_token = api(session, "POST", f"/app/installations/{installation_id}/access_tokens")["token"]
        installed = requests.Session()
        installed.headers.update({
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {discovery_token}",
            "X-GitHub-Api-Version": "2022-11-28",
        })
        for repo in pages(installed, "/installation/repositories", "repositories"):
            full_name = repo["full_name"]
            try:
                if (repo.get("private") and os.environ.get("ALLOW_PRIVATE") != "true") or repo.get("archived") or repo.get("disabled"):
                    continue
                token = api(
                    session, "POST", f"/app/installations/{installation_id}/access_tokens",
                    json={"repository_ids": [repo["id"]]},
                )["token"]
                repo_session = requests.Session()
                repo_session.headers.update({
                    "Accept": "application/vnd.github+json",
                    "Authorization": f"Bearer {token}",
                    "X-GitHub-Api-Version": "2022-11-28",
                })
                composer = repo_session.get(f"{API}/repos/{full_name}/contents/composer.json", timeout=TIMEOUT)
                if composer.status_code == 404:
                    continue
                composer.raise_for_status()
                outcome = PackageUpgrade(BotConfig(github_token=token, repos=(full_name,))).process_repos()[0]
                processed += 1
                failures += int(outcome.failed)
            except (requests.RequestException, RuntimeError, ValueError) as error:
                failures += 1
                print(f"{full_name}: {error}", file=sys.stderr)
    print(f"Processed {processed} public Composer repositories; {failures} had errors.")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(run())
