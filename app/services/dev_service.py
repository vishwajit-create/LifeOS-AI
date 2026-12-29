"""Developer Assistant service: projects, project tasks, error notes, and GitHub lookup."""

from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.database.models import Project, ProjectTask


async def add_project(
    session: AsyncSession,
    *,
    user_id: int,
    name: str,
    description: str | None = None,
    repo_url: str | None = None,
    deployment_url: str | None = None,
) -> Project:
    """Register or update a software project."""
    stmt = select(Project).where(
        Project.user_id == user_id, Project.name.ilike(name.strip())
    )
    proj = (await session.execute(stmt)).scalar_one_or_none()
    if proj is not None:
        if description is not None:
            proj.description = description
        if repo_url is not None:
            proj.repo_url = repo_url
        if deployment_url is not None:
            proj.deployment_url = deployment_url
        await session.flush()
        return proj

    proj = Project(
        user_id=user_id,
        name=name.strip(),
        description=description,
        repo_url=repo_url,
        deployment_url=deployment_url,
        status="active",
    )
    session.add(proj)
    await session.flush()
    return proj


async def list_projects(session: AsyncSession, *, user_id: int) -> list[Project]:
    """List user's software projects."""
    stmt = (
        select(Project)
        .where(Project.user_id == user_id)
        .order_by(Project.updated_at.desc())
    )
    return list((await session.execute(stmt)).scalars().all())


async def get_project_by_name(
    session: AsyncSession, *, user_id: int, name: str
) -> Project | None:
    """Find project by case-insensitive partial match."""
    stmt = select(Project).where(
        Project.user_id == user_id, Project.name.ilike(f"%{name.strip()}%")
    )
    return (await session.execute(stmt)).scalars().first()


async def add_project_task(
    session: AsyncSession,
    *,
    user_id: int,
    project_id: int,
    title: str,
    details: str | None = None,
    priority: str = "medium",
) -> ProjectTask:
    """Create a development task under a project."""
    task = ProjectTask(
        user_id=user_id,
        project_id=project_id,
        title=title.strip(),
        details=details,
        priority=priority if priority in {"low", "medium", "high", "urgent"} else "medium",
        status="pending",
    )
    session.add(task)
    await session.flush()
    return task


async def list_project_tasks(
    session: AsyncSession,
    *,
    user_id: int,
    project_id: int | None = None,
    status: str = "pending",
) -> list[ProjectTask]:
    """List development tasks."""
    stmt = select(ProjectTask).where(ProjectTask.user_id == user_id)
    if project_id is not None:
        stmt = stmt.where(ProjectTask.project_id == project_id)
    if status != "all":
        stmt = stmt.where(ProjectTask.status == status)
    stmt = stmt.order_by(ProjectTask.id.desc())
    return list((await session.execute(stmt)).scalars().all())


async def complete_project_task(
    session: AsyncSession, *, user_id: int, task_id: int
) -> ProjectTask | None:
    """Mark a project task as completed."""
    stmt = select(ProjectTask).where(
        ProjectTask.id == task_id, ProjectTask.user_id == user_id
    )
    task = (await session.execute(stmt)).scalar_one_or_none()
    if task is None:
        return None
    task.status = "completed"
    await session.flush()
    return task


async def save_project_error_note(
    session: AsyncSession, *, user_id: int, project_name: str, error_text: str
) -> Project | None:
    """Append an error snippet or debugging note to a project."""
    proj = await get_project_by_name(session, user_id=user_id, name=project_name)
    if proj is None:
        proj = await add_project(session, user_id=user_id, name=project_name)
    existing = proj.error_notes or ""
    separator = "\n---\n" if existing else ""
    proj.error_notes = f"{existing}{separator}{error_text.strip()}"
    await session.flush()
    return proj


async def fetch_github_repo_info(owner_repo: str) -> dict[str, Any]:
    """Fetch read-only repository status and open issues count from GitHub REST API."""
    repo = owner_repo.strip().lstrip("https://github.com/").rstrip("/")
    if "/" not in repo:
        return {"error": "Expected owner/repo format, e.g. 'fastapi/fastapi'."}

    headers = {"Accept": "application/vnd.github+json", "User-Agent": "LifeOS-AI"}
    settings = get_settings()
    if settings.github_token:
        headers["Authorization"] = f"Bearer {settings.github_token}"

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(
                f"https://api.github.com/repos/{repo}", headers=headers
            )
            if resp.status_code != 200:
                return {
                    "error": f"GitHub API returned {resp.status_code}",
                    "repo": repo,
                }
            data = resp.json()
            return {
                "full_name": data.get("full_name"),
                "default_branch": data.get("default_branch"),
                "open_issues_count": data.get("open_issues_count"),
                "stargazers_count": data.get("stargazers_count"),
                "pushed_at": data.get("pushed_at"),
                "html_url": data.get("html_url"),
            }
    except Exception as exc:
        return {"error": str(exc), "repo": repo}
