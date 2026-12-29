"""Developer Assistant agent helpers."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.services import dev_service, monitoring_service

DEV_INSTRUCTIONS = (
    "Developer Assistant: track software projects, deployment URLs, dev tasks, error logs, "
    "website/API uptime monitoring, SQL/code generation, and read-only GitHub repository status. "
    "Never run shell commands, deploy code, or modify production databases."
)


async def format_dev_dashboard(session: AsyncSession, *, user_id: int) -> str:
    """Format projects, pending dev tasks, and monitored services."""
    projects = await dev_service.list_projects(session, user_id=user_id)
    tasks = await dev_service.list_project_tasks(session, user_id=user_id, status="pending")
    services = await monitoring_service.list_monitored_services(session, user_id=user_id)

    lines = ["💻 *Developer Dashboard*"]
    lines.append("\n*Projects:*")
    if projects:
        for p in projects[:8]:
            url = f" — {p.deployment_url}" if p.deployment_url else ""
            lines.append(f"  • [{p.id}] *{p.name}* ({p.status}){url}")
    else:
        lines.append("  • No projects registered")

    lines.append("\n*Pending Dev Tasks:*")
    if tasks:
        for t in tasks[:10]:
            lines.append(f"  • [{t.id}] {t.title} ({t.priority})")
    else:
        lines.append("  • None")

    lines.append("\n*Monitored Services:*")
    if services:
        for s in services:
            icon = "🟢" if s.last_status == "up" else ("🔴" if s.last_status == "down" else "⚪")
            lines.append(f"  • {icon} {s.name} ({s.url}) — {s.last_status}")
    else:
        lines.append("  • None configured")

    return "\n".join(lines)
