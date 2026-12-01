"""Automated unit tests for DevTrack MCP Server."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest

import server
from src import db, github_client, resume_matcher, web_tools


def test_db_crud_and_summary(tmp_path: Path) -> None:
    db_path = tmp_path / "test.db"

    created = db.add_application(
        db_path,
        company="Stripe",
        role="Backend Software Engineer",
        status="applied",
        url="https://stripe.com/jobs",
        notes="Referred by alumni",
    )
    assert created["id"] == 1
    assert created["company"] == "Stripe"
    assert created["status"] == "applied"

    updated = db.update_application(db_path, app_id=1, status="interview", notes="OA passed")
    assert updated["status"] == "interview"
    assert updated["notes"] == "OA passed"

    rows = db.list_applications(db_path, status="interview")
    assert len(rows) == 1
    assert rows[0]["company"] == "Stripe"

    summary = db.get_summary(db_path)
    assert summary["total"] == 1
    assert summary["by_status"] == {"interview": 1}


def test_dsa_tracker_crud_and_filters(tmp_path: Path) -> None:
    db_path = tmp_path / "dsa_test.db"

    prob1 = db.log_dsa_problem(
        db_path,
        title="Number of Islands",
        topic="Graphs",
        difficulty="medium",
        status="solved",
        notes="DFS grid traversal",
        needs_revision=True,
    )
    assert prob1["id"] == 1
    assert prob1["needs_revision"] is True

    db.log_dsa_problem(
        db_path,
        title="Two Sum",
        topic="Arrays",
        difficulty="easy",
        status="solved",
        needs_revision=False,
    )

    graph_rows = db.list_dsa_problems(db_path, topic="graph")
    assert len(graph_rows) == 1
    assert graph_rows[0]["title"] == "Number of Islands"

    rev_rows = db.list_dsa_problems(db_path, needs_revision_only=True)
    assert len(rev_rows) == 1

    summary = db.get_summary(db_path)
    assert summary["dsa_total"] == 2
    assert summary["dsa_needs_revision"] == 1


def test_db_validation_and_readonly_sql(tmp_path: Path) -> None:
    db_path = tmp_path / "test.db"
    db.add_application(db_path, company="Google", role="SWE", status="oa")

    with pytest.raises(ValueError):
        db.add_application(db_path, company="Acme", role="Dev", status="unknown_status")

    rows = db.run_readonly_query(
        db_path, "SELECT company, status FROM applications WHERE status = 'oa'"
    )
    assert rows == [{"company": "Google", "status": "oa"}]

    for bad_sql in [
        "DELETE FROM applications",
        "DROP TABLE applications",
        "SELECT * FROM applications; DROP TABLE applications",
        "PRAGMA table_info(applications)",
    ]:
        with pytest.raises(ValueError):
            db.run_readonly_query(db_path, bad_sql)


def test_github_client_mocked() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/repos/octocat/Hello-World":
            return httpx.Response(
                200,
                json={
                    "full_name": "octocat/Hello-World",
                    "description": "My first repo",
                    "language": "Python",
                    "stargazers_count": 42,
                    "forks_count": 10,
                    "open_issues_count": 2,
                    "topics": ["mcp"],
                    "default_branch": "main",
                    "html_url": "https://github.com/octocat/Hello-World",
                    "updated_at": "2026-01-01T00:00:00Z",
                },
            )
        if request.url.path == "/repos/octocat/Hello-World/issues":
            return httpx.Response(
                200,
                json=[
                    {
                        "number": 1,
                        "title": "Fix bug",
                        "state": "open",
                        "user": {"login": "dev1"},
                        "labels": [{"name": "bug"}],
                        "comments": 3,
                        "html_url": "https://github.com/octocat/Hello-World/issues/1",
                    },
                    {
                        "number": 2,
                        "title": "PR item should be filtered",
                        "state": "open",
                        "pull_request": {"url": "https://api.github.com/..."},
                    },
                ],
            )
        if request.url.path == "/search/issues":
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "repository_url": "https://api.github.com/repos/org/cool-repo",
                            "number": 17,
                            "title": "Add unit tests for parser",
                            "labels": [{"name": "good first issue"}],
                            "comments": 1,
                            "updated_at": "2026-12-01T00:00:00Z",
                            "html_url": "https://github.com/org/cool-repo/issues/17",
                        }
                    ]
                },
            )
        return httpx.Response(404, json={"message": "Not Found"})

    async def run_checks() -> None:
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            info = await github_client.fetch_repo_info("octocat", "Hello-World", client=client)
            assert info["stars"] == 42
            assert info["language"] == "Python"

            issues = await github_client.fetch_repo_issues("octocat", "Hello-World", client=client)
            assert issues["count"] == 1
            assert issues["issues"][0]["title"] == "Fix bug"

            gfi = await github_client.find_good_first_issues(
                language="python", query="fastapi", client=client
            )
            assert gfi["count"] == 1
            assert gfi["issues"][0]["repo"] == "org/cool-repo"

            missing = await github_client.fetch_repo_info("octocat", "nope", client=client)
            assert "not found" in missing["error"].lower()

    asyncio.run(run_checks())


def test_web_tools_scraper_and_ssrf_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            text=(
                "<html><head><title>Backend SDE - Acme</title>"
                "<meta name='description' content='Build Python APIs'/></head>"
                "<body><h1>Software Engineer</h1>"
                "<p>We use Python, FastAPI, Docker, PostgreSQL, and Pytest.</p>"
                "<script>console.log('ignored');</script></body></html>"
            ),
        )

    async def run_checks() -> None:
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            scraped = await web_tools.scrape_job_posting(
                "https://jobs.example.com/123", client=client
            )
            assert scraped["title"] == "Backend SDE - Acme"
            assert scraped["heading"] == "Software Engineer"
            assert "python" in scraped["detected_skills"]
            assert "fastapi" in scraped["detected_skills"]
            assert "ignored" not in scraped["content_excerpt"]

            blocked_local = await web_tools.scrape_job_posting("http://127.0.0.1:8000/secret")
            assert "not allowed" in blocked_local["error"].lower()

            blocked_scheme = await web_tools.scrape_job_posting("file:///C:/Windows/win.ini")
            assert "http" in blocked_scheme["error"].lower()

        monkeypatch.setattr(
            web_tools,
            "_ddgs_text_sync",
            lambda q, lim: [{"title": "Example", "href": "https://example.com", "body": f"Result for {q}"}],
        )
        search_res = await web_tools.search_web("fastapi mcp", limit=3)
        assert search_res["count"] == 1
        assert search_res["results"][0]["url"] == "https://example.com"

    asyncio.run(run_checks())


def test_resume_matcher_scoring() -> None:
    resume_txt = (
        "Software Engineer skilled in Python, FastAPI, SQL, Docker, Git, and Pytest. "
        "Built REST API services and an MCP server."
    )
    jd_txt = (
        "Looking for a Software Engineer with Python, FastAPI, Docker, PostgreSQL, "
        "and Kubernetes experience to build REST API backends."
    )
    result = resume_matcher.match_resume_to_job(
        job_description=jd_txt, resume_text=resume_txt
    )
    assert result["overall_match_pct"] > 40.0
    assert "python" in result["matched_skills"]
    assert "fastapi" in result["matched_skills"]
    assert "kubernetes" in result["missing_skills"]

    fallback_res = resume_matcher.match_resume_to_job(
        job_description=jd_txt,
        resume_path=r"C:\does\not\exist\Resume.pdf",
        resume_text=resume_txt,
    )
    assert fallback_res["resume_source"] == "inline_text"
    assert "warning" in fallback_res
    assert fallback_res["overall_match_pct"] > 40.0


def test_mcp_server_registrations(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEVTRACK_DB_PATH", str(tmp_path / "mcp_test.db"))

    async def inspect_mcp() -> None:
        tools = await server.mcp.list_tools()
        tool_names = {t.name for t in tools}
        assert {
            "add_job_application",
            "update_application_status",
            "list_job_applications",
            "log_dsa_problem",
            "list_dsa_problems",
            "query_tracker_sql",
            "get_github_repo_info",
            "list_github_issues",
            "search_github_repos",
            "find_good_first_issues",
            "search_web",
            "scrape_job_posting",
            "match_resume_to_job",
        }.issubset(tool_names)

        resources = await server.mcp.list_resources()
        assert any(str(r.uri) == "tracker://summary" for r in resources)

        prompts = await server.mcp.list_prompts()
        prompt_names = {p.name for p in prompts}
        assert {"analyze_github_repo", "tailor_resume_for_job"}.issubset(prompt_names)

        summary_json = server.tracker_summary_resource()
        summary = json.loads(summary_json)
        assert summary["total"] == 0
        assert summary["dsa_total"] == 0
        assert "applications" in summary["schemas"]
        assert "dsa_problems" in summary["schemas"]

    asyncio.run(inspect_mcp())
