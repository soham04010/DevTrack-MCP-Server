"""Async GitHub REST API client for DevTrack MCP Server."""

from __future__ import annotations

import os
from typing import Any

import httpx

GITHUB_API_BASE = "https://api.github.com"


def _build_headers(token: str | None = None) -> dict[str, str]:
    resolved_token = token or os.getenv("GITHUB_TOKEN", "").strip()
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "devtrack-mcp-server/1.0",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if resolved_token:
        headers["Authorization"] = f"Bearer {resolved_token}"
    return headers


def _format_api_error(response: httpx.Response, context: str) -> str:
    if response.status_code == 404:
        return f"GitHub resource not found for {context}. Check owner/repo spelling."
    if response.status_code == 403:
        return (
            f"GitHub API rate limit or permission error (403) for {context}. "
            "Set GITHUB_TOKEN in your environment to increase rate limits."
        )
    return f"GitHub API error ({response.status_code}) for {context}: {response.text[:200]}"


async def _get_json(
    path: str,
    context: str,
    *,
    params: dict[str, Any] | None = None,
    client: httpx.AsyncClient | None = None,
    token: str | None = None,
) -> tuple[Any | None, str | None]:
    """Perform a GET request against GitHub API and return (json_data, error_message)."""
    url = f"{GITHUB_API_BASE}{path}"
    owns_client = client is None
    active_client = client or httpx.AsyncClient(timeout=15.0)
    try:
        resp = await active_client.get(url, headers=_build_headers(token), params=params)
        if resp.status_code != 200:
            return None, _format_api_error(resp, context)
        return resp.json(), None
    finally:
        if owns_client:
            await active_client.aclose()


async def fetch_repo_info(
    owner: str,
    repo: str,
    *,
    client: httpx.AsyncClient | None = None,
    token: str | None = None,
) -> dict[str, Any]:
    """Fetch metadata for a public GitHub repository."""
    data, error = await _get_json(
        f"/repos/{owner.strip()}/{repo.strip()}",
        f"{owner}/{repo}",
        client=client,
        token=token,
    )
    if error:
        return {"error": error}
    return {
        "full_name": data.get("full_name"),
        "description": data.get("description") or "",
        "language": data.get("language") or "Unknown",
        "stars": data.get("stargazers_count", 0),
        "forks": data.get("forks_count", 0),
        "open_issues": data.get("open_issues_count", 0),
        "topics": data.get("topics", []),
        "default_branch": data.get("default_branch", "main"),
        "html_url": data.get("html_url"),
        "updated_at": data.get("updated_at"),
    }


async def fetch_repo_issues(
    owner: str,
    repo: str,
    *,
    state: str = "open",
    limit: int = 10,
    client: httpx.AsyncClient | None = None,
    token: str | None = None,
) -> dict[str, Any]:
    """Fetch recent issues (excluding pull requests) for a GitHub repository."""
    normalized_state = state.strip().lower()
    if normalized_state not in ("open", "closed", "all"):
        return {"error": "Invalid state. Use 'open', 'closed', or 'all'."}

    safe_limit = max(1, min(limit, 30))
    raw_items, error = await _get_json(
        f"/repos/{owner.strip()}/{repo.strip()}/issues",
        f"{owner}/{repo} issues",
        params={"state": normalized_state, "per_page": safe_limit},
        client=client,
        token=token,
    )
    if error:
        return {"error": error}

    issues = [
        {
            "number": item.get("number"),
            "title": item.get("title"),
            "state": item.get("state"),
            "author": (item.get("user") or {}).get("login", "unknown"),
            "labels": [lbl.get("name") for lbl in item.get("labels", []) if lbl.get("name")],
            "comments": item.get("comments", 0),
            "html_url": item.get("html_url"),
        }
        for item in raw_items
        if "pull_request" not in item
    ]
    return {"repo": f"{owner}/{repo}", "count": len(issues), "issues": issues}


async def search_repos(
    query: str,
    *,
    limit: int = 5,
    client: httpx.AsyncClient | None = None,
    token: str | None = None,
) -> dict[str, Any]:
    """Search public GitHub repositories by keyword, sorted by stars."""
    cleaned_query = query.strip()
    if not cleaned_query:
        return {"error": "Search query cannot be empty."}

    safe_limit = max(1, min(limit, 20))
    data, error = await _get_json(
        "/search/repositories",
        f"search '{cleaned_query}'",
        params={"q": cleaned_query, "sort": "stars", "order": "desc", "per_page": safe_limit},
        client=client,
        token=token,
    )
    if error:
        return {"error": error}

    items = data.get("items", [])
    return {
        "query": cleaned_query,
        "results": [
            {
                "full_name": item.get("full_name"),
                "stars": item.get("stargazers_count", 0),
                "language": item.get("language") or "Unknown",
                "description": item.get("description") or "",
                "html_url": item.get("html_url"),
            }
            for item in items
        ],
    }


async def find_good_first_issues(
    language: str = "python",
    query: str = "",
    *,
    limit: int = 10,
    client: httpx.AsyncClient | None = None,
    token: str | None = None,
) -> dict[str, Any]:
    """Find open beginner-friendly 'good first issue' tickets across GitHub."""
    safe_limit = max(1, min(limit, 20))
    qualifiers = ['label:"good first issue"', "state:open", "is:issue", "no:assignee"]
    if language.strip():
        qualifiers.append(f"language:{language.strip()}")
    if query.strip():
        qualifiers.insert(0, query.strip())

    search_q = " ".join(qualifiers)
    data, error = await _get_json(
        "/search/issues",
        f"good-first-issues '{search_q}'",
        params={"q": search_q, "sort": "updated", "order": "desc", "per_page": safe_limit},
        client=client,
        token=token,
    )
    if error:
        return {"error": error}

    items = data.get("items", [])
    issues = []
    for item in items:
        repo_url = item.get("repository_url", "")
        repo_name = "/".join(repo_url.split("/")[-2:]) if repo_url else "unknown"
        issues.append(
            {
                "repo": repo_name,
                "number": item.get("number"),
                "title": item.get("title"),
                "labels": [lbl.get("name") for lbl in item.get("labels", []) if lbl.get("name")],
                "comments": item.get("comments", 0),
                "updated_at": item.get("updated_at"),
                "html_url": item.get("html_url"),
            }
        )
    return {"query": search_q, "count": len(issues), "issues": issues}
