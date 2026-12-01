"""DevTrack MCP Server: Job & DSA Tracker, GitHub Explorer, Web Search, and Resume Matcher."""

from __future__ import annotations

import argparse
import json
import logging
import sys

from dotenv import load_dotenv
from mcp.server.mcpserver import MCPServer

from src import db, github_client, resume_matcher, web_tools

load_dotenv()

# Always log to stderr so stdio JSON-RPC messages on stdout are never corrupted.
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    stream=sys.stderr,
)
logger = logging.getLogger("devtrack-mcp")

mcp = MCPServer(
    name="devtrack-mcp",
    instructions=(
        "Use DevTrack tools to track SDE/AI job applications and DSA prep in SQLite, "
        "search the web, scrape job postings, match resumes against job descriptions, "
        "and explore GitHub repositories and beginner-friendly issues."
    ),
)


@mcp.tool()
def add_job_application(
    company: str,
    role: str,
    status: str = "applied",
    url: str = "",
    notes: str = "",
) -> str:
    """Add a new job application to the local SQLite tracker.

    Args:
        company: Company name (e.g., "Google", "Stripe").
        role: Role title (e.g., "Software Engineer", "AI Engineer").
        status: One of saved, applied, oa, interview, offer, rejected.
        url: Optional job posting URL.
        notes: Optional notes (referral, tech stack, interview date).
    """
    try:
        record = db.add_application(
            db.get_default_db_path(),
            company=company,
            role=role,
            status=status,
            url=url,
            notes=notes,
        )
        return json.dumps({"ok": True, "application": record}, indent=2)
    except ValueError as exc:
        return json.dumps({"ok": False, "error": str(exc)})


@mcp.tool()
def update_application_status(
    app_id: int,
    status: str,
    notes: str | None = None,
) -> str:
    """Update the status (and optionally notes) of an existing job application.

    Args:
        app_id: Numeric ID of the application.
        status: New status (saved, applied, oa, interview, offer, rejected).
        notes: Optional replacement notes string.
    """
    try:
        record = db.update_application(
            db.get_default_db_path(),
            app_id=app_id,
            status=status,
            notes=notes,
        )
        return json.dumps({"ok": True, "application": record}, indent=2)
    except (ValueError, LookupError) as exc:
        return json.dumps({"ok": False, "error": str(exc)})


@mcp.tool()
def list_job_applications(status: str = "", limit: int = 25) -> str:
    """List tracked job applications, optionally filtered by status.

    Args:
        status: Optional filter (saved, applied, oa, interview, offer, rejected).
        limit: Maximum number of rows to return (1-100).
    """
    try:
        rows = db.list_applications(
            db.get_default_db_path(),
            status=status,
            limit=limit,
        )
        return json.dumps({"ok": True, "count": len(rows), "applications": rows}, indent=2)
    except ValueError as exc:
        return json.dumps({"ok": False, "error": str(exc)})


@mcp.tool()
def log_dsa_problem(
    title: str,
    topic: str,
    difficulty: str = "medium",
    status: str = "solved",
    platform: str = "LeetCode",
    url: str = "",
    notes: str = "",
    needs_revision: bool = False,
) -> str:
    """Log a DSA or interview prep problem into the local SQLite database.

    Args:
        title: Problem title (e.g., "Two Sum", "LRU Cache").
        topic: Topic name (e.g., "Arrays", "Graphs", "Dynamic Programming").
        difficulty: One of easy, medium, hard.
        status: One of todo, attempted, solved.
        platform: Platform name (default: LeetCode).
        url: Optional link to the problem.
        notes: Optional approach/time-complexity notes.
        needs_revision: True if you want to revisit this problem later.
    """
    try:
        record = db.log_dsa_problem(
            db.get_default_db_path(),
            title=title,
            topic=topic,
            difficulty=difficulty,
            status=status,
            platform=platform,
            url=url,
            notes=notes,
            needs_revision=needs_revision,
        )
        return json.dumps({"ok": True, "problem": record}, indent=2)
    except ValueError as exc:
        return json.dumps({"ok": False, "error": str(exc)})


@mcp.tool()
def list_dsa_problems(
    topic: str = "",
    difficulty: str = "",
    needs_revision_only: bool = False,
    limit: int = 25,
) -> str:
    """List logged DSA problems with optional filters for topic, difficulty, or revision.

    Args:
        topic: Optional topic substring filter (e.g., "graph", "dp").
        difficulty: Optional filter (easy, medium, hard).
        needs_revision_only: If True, return only problems flagged for revision.
        limit: Maximum number of rows to return (1-100).
    """
    try:
        rows = db.list_dsa_problems(
            db.get_default_db_path(),
            topic=topic,
            difficulty=difficulty,
            needs_revision_only=needs_revision_only,
            limit=limit,
        )
        return json.dumps({"ok": True, "count": len(rows), "problems": rows}, indent=2)
    except ValueError as exc:
        return json.dumps({"ok": False, "error": str(exc)})


@mcp.tool()
def query_tracker_sql(sql: str) -> str:
    """Run a read-only SELECT query on applications or dsa_problems for analytics.

    Tables:
    - applications(id, company, role, status, url, notes, created_at, updated_at)
    - dsa_problems(id, title, platform, topic, difficulty, status, url, notes, needs_revision, created_at, updated_at)
    """
    try:
        rows = db.run_readonly_query(db.get_default_db_path(), sql=sql)
        return json.dumps({"ok": True, "count": len(rows), "rows": rows}, indent=2)
    except ValueError as exc:
        return json.dumps({"ok": False, "error": str(exc)})


@mcp.tool()
async def get_github_repo_info(owner: str, repo: str) -> str:
    """Fetch stars, forks, language, topics, and open issue count for a GitHub repo.

    Args:
        owner: GitHub username or org (e.g., "modelcontextprotocol").
        repo: Repository name (e.g., "quickstart-resources").
    """
    result = await github_client.fetch_repo_info(owner, repo)
    return json.dumps(result, indent=2)


@mcp.tool()
async def list_github_issues(
    owner: str,
    repo: str,
    state: str = "open",
    limit: int = 10,
) -> str:
    """List recent GitHub issues (excluding pull requests) for a repository.

    Args:
        owner: GitHub username or org.
        repo: Repository name.
        state: Issue state filter: open, closed, or all.
        limit: Maximum number of issues to fetch (1-30).
    """
    result = await github_client.fetch_repo_issues(
        owner, repo, state=state, limit=limit
    )
    return json.dumps(result, indent=2)


@mcp.tool()
async def search_github_repos(query: str, limit: int = 5) -> str:
    """Search public GitHub repositories sorted by stars.

    Args:
        query: Search keywords (e.g., "fastmcp python", "rag evaluation").
        limit: Maximum number of results (1-20).
    """
    result = await github_client.search_repos(query, limit=limit)
    return json.dumps(result, indent=2)


@mcp.tool()
async def find_good_first_issues(
    language: str = "python",
    query: str = "",
    limit: int = 10,
) -> str:
    """Find open, unassigned 'good first issue' tickets on GitHub to contribute to.

    Args:
        language: Programming language filter (e.g., "python", "typescript", "java").
        query: Optional keyword filter (e.g., "fastapi", "mcp", "cli").
        limit: Maximum number of issues to return (1-20).
    """
    result = await github_client.find_good_first_issues(
        language=language, query=query, limit=limit
    )
    return json.dumps(result, indent=2)


@mcp.tool()
async def search_web(query: str, limit: int = 5) -> str:
    """Search the public web via DuckDuckGo (no API key required).

    Args:
        query: Search query (e.g., "Stripe SDE intern interview experience", "FastAPI docs").
        limit: Maximum number of search results (1-10).
    """
    result = await web_tools.search_web(query, limit=limit)
    return json.dumps(result, indent=2)


@mcp.tool()
async def scrape_job_posting(url: str) -> str:
    """Fetch a public job posting URL and extract its title, detected tech skills, and text.

    Args:
        url: Public http:// or https:// job posting URL.
    """
    result = await web_tools.scrape_job_posting(url)
    return json.dumps(result, indent=2)


@mcp.tool()
def match_resume_to_job(
    job_description: str,
    resume_path: str = "",
    resume_text: str = "",
) -> str:
    """Score how well a resume (PDF path or plain text) matches a job description.

    Uses TF-IDF cosine similarity + SDE/AI skill coverage to return an overall match %,
    matched skills, and missing keywords.

    Args:
        job_description: Full text of the job description.
        resume_path: Optional local path to a PDF resume file.
        resume_text: Optional plain text of your resume (used if resume_path is empty).
    """
    try:
        result = resume_matcher.match_resume_to_job(
            job_description=job_description,
            resume_path=resume_path,
            resume_text=resume_text,
        )
        return json.dumps({"ok": True, **result}, indent=2)
    except (ValueError, FileNotFoundError) as exc:
        return json.dumps({"ok": False, "error": str(exc)})


@mcp.resource("tracker://summary")
def tracker_summary_resource() -> str:
    """Live summary of tracked job applications, DSA prep stats, and SQLite schemas."""
    summary = db.get_summary(db.get_default_db_path())
    summary["schemas"] = {
        "applications": (
            "applications(id INTEGER PRIMARY KEY, company TEXT, role TEXT, "
            "status TEXT, url TEXT, notes TEXT, created_at TEXT, updated_at TEXT)"
        ),
        "dsa_problems": (
            "dsa_problems(id INTEGER PRIMARY KEY, title TEXT, platform TEXT, topic TEXT, "
            "difficulty TEXT, status TEXT, url TEXT, notes TEXT, needs_revision INTEGER, "
            "created_at TEXT, updated_at TEXT)"
        ),
    }
    return json.dumps(summary, indent=2)


@mcp.prompt()
def analyze_github_repo(owner: str, repo: str) -> str:
    """Reusable prompt template to inspect a GitHub repo for architecture and learning."""
    return (
        f"Use get_github_repo_info and list_github_issues for '{owner}/{repo}'. "
        "Summarize what the project does, its tech stack, how active it is, and "
        "recommend 2-3 good beginner issues or architectural patterns to learn from."
    )


@mcp.prompt()
def tailor_resume_for_job(job_url: str, resume_path: str) -> str:
    """Reusable prompt template to scrape a job posting and score resume fit."""
    return (
        f"1) Call scrape_job_posting on '{job_url}'. "
        f"2) Pass its content_excerpt as job_description to match_resume_to_job with resume_path='{resume_path}'. "
        "3) Summarize the match score, missing keywords, and suggest 3 resume bullet improvements."
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the DevTrack MCP Server.")
    parser.add_argument(
        "--transport",
        choices=["stdio", "streamable-http"],
        default="stdio",
        help="MCP transport mode (default: stdio).",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Host for streamable-http.")
    parser.add_argument("--port", type=int, default=8000, help="Port for streamable-http.")
    args = parser.parse_args()

    logger.info("Starting devtrack-mcp using transport=%s", args.transport)
    if args.transport == "streamable-http":
        mcp.run(transport="streamable-http", host=args.host, port=args.port)
    else:
        mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
