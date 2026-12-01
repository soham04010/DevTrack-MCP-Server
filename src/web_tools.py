"""Web search and job-posting scraping utilities for DevTrack MCP Server."""

from __future__ import annotations

import asyncio
import ipaddress
from typing import Any
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup
from ddgs import DDGS

from src.resume_matcher import extract_skills

_BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


def validate_public_http_url(url: str) -> str:
    """Validate that a URL is an external http(s) URL and not a private/local address."""
    cleaned = url.strip()
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https"):
        raise ValueError("URL must start with http:// or https://.")
    if not parsed.hostname:
        raise ValueError("URL must include a valid hostname.")

    host = parsed.hostname.lower()
    if host in ("localhost", "0.0.0.0") or host.endswith(".local"):
        raise ValueError("Localhost and .local URLs are not allowed.")

    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise ValueError("Private or loopback IP addresses are not allowed.")
    except ValueError as exc:
        # Hostname is a domain name rather than an IP literal unless our own message triggered.
        if "not allowed" in str(exc):
            raise
    return cleaned


def _ddgs_text_sync(query: str, limit: int) -> list[dict[str, Any]]:
    try:
        results = list(DDGS(timeout=15).text(query, max_results=limit, backend="all"))
        if results:
            return results
    except Exception:
        # Retry with a shorter keyword query when long queries hit strict engine matching.
        words = [w for w in query.split() if len(w) > 2]
        if len(words) > 4:
            short_query = " ".join(words[:4])
            return list(DDGS(timeout=15).text(short_query, max_results=limit, backend="all"))
        raise
    return []


async def search_web(query: str, *, limit: int = 5) -> dict[str, Any]:
    """Search the public web via DuckDuckGo without requiring an API key."""
    cleaned = query.strip()
    if not cleaned:
        return {"error": "Search query cannot be empty."}
    safe_limit = max(1, min(limit, 10))
    try:
        raw_results = await asyncio.to_thread(_ddgs_text_sync, cleaned, safe_limit)
        results = [
            {
                "title": item.get("title", ""),
                "url": item.get("href", ""),
                "snippet": item.get("body", ""),
            }
            for item in raw_results
        ]
        return {"query": cleaned, "count": len(results), "results": results}
    except Exception as exc:
        return {"error": f"Web search failed: {exc}"}


async def scrape_job_posting(
    url: str,
    *,
    client: httpx.AsyncClient | None = None,
    max_chars: int = 4000,
) -> dict[str, Any]:
    """Fetch a public job posting URL and extract title, detected skills, and clean text."""
    try:
        safe_url = validate_public_http_url(url)
    except ValueError as exc:
        return {"error": str(exc)}

    owns_client = client is None
    active_client = client or httpx.AsyncClient(timeout=15.0, follow_redirects=True)
    try:
        resp = await active_client.get(safe_url, headers=_BROWSER_HEADERS)
        if resp.status_code != 200:
            return {"error": f"Failed to fetch URL (HTTP {resp.status_code})."}

        soup = BeautifulSoup(resp.text, "html.parser")
        for tag in soup(["script", "style", "noscript", "svg"]):
            tag.decompose()

        title = soup.title.get_text(" ", strip=True) if soup.title else ""
        h1_tag = soup.find("h1")
        heading = h1_tag.get_text(" ", strip=True) if h1_tag else ""
        meta_desc_tag = soup.find("meta", attrs={"name": "description"})
        meta_desc = (
            meta_desc_tag.get("content", "").strip()
            if meta_desc_tag and meta_desc_tag.get("content")
            else ""
        )

        body_text = " ".join(soup.get_text(" ", strip=True).split())
        detected_skills = extract_skills(body_text)
        excerpt = body_text[:max_chars]

        return {
            "url": str(resp.url),
            "title": title,
            "heading": heading,
            "meta_description": meta_desc,
            "detected_skills": detected_skills,
            "content_excerpt": excerpt,
            "truncated": len(body_text) > max_chars,
        }
    except httpx.HTTPError as exc:
        return {"error": f"HTTP error fetching job posting: {exc}"}
    finally:
        if owns_client:
            await active_client.aclose()
