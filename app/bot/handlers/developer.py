"""Developer Assistant Telegram handlers."""

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.developer_agent import format_dev_dashboard
from app.agents.orchestrator import LifeOSOrchestrator
from app.bot.keyboards import confirmation_keyboard
from app.database.models import User
from app.services import dev_service, monitoring_service

router = Router(name="developer")
_orchestrator = LifeOSOrchestrator()


@router.message(F.text == "Developer")
async def btn_developer(message: Message, session: AsyncSession, db_user: User) -> None:
    text = await format_dev_dashboard(session, user_id=db_user.id)
    text += (
        "\n\n*Commands:*\n"
        "• `/dev add <project> [url]`\n"
        "• `/dev monitor <name> <https://...>`\n"
        "• `/dev status` — Run live health checks\n"
        "• `/dev task <project> | <task>`\n"
        "• `/dev error <project> | <error log>`\n"
        "• `/dev github <owner/repo>`"
    )
    await message.answer(text, parse_mode="Markdown")


@router.message(Command("dev"))
async def cmd_dev(message: Message, session: AsyncSession, db_user: User) -> None:
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        await btn_developer(message, session, db_user)
        return

    arg = parts[1].strip()
    lower = arg.lower()

    if lower.startswith("add "):
        tokens = arg[4:].strip().split(maxsplit=1)
        name = tokens[0]
        url = tokens[1].strip() if len(tokens) > 1 else None
        proj = await dev_service.add_project(
            session, user_id=db_user.id, name=name, deployment_url=url
        )
        await message.answer(f"💻 Registered project [#{proj.id}]: *{proj.name}*", parse_mode="Markdown")
        return

    if lower.startswith("monitor "):
        tokens = arg[8:].strip().split(maxsplit=1)
        if len(tokens) != 2:
            await message.answer("Usage: `/dev monitor <name> <https://url>`")
            return
        try:
            svc = await monitoring_service.add_monitored_service(
                session, user_id=db_user.id, name=tokens[0], url=tokens[1]
            )
            await message.answer(f"📡 Monitoring *{svc.name}* ({svc.url})", parse_mode="Markdown")
        except ValueError as exc:
            await message.answer(f"❌ {exc}")
        return

    if lower == "status":
        services = await monitoring_service.list_monitored_services(
            session, user_id=db_user.id
        )
        if not services:
            await message.answer("No monitored services yet. Use `/dev monitor <name> <url>`.")
            return
        lines = ["📡 *Live Website/API Status:*"]
        for svc in services:
            res = await monitoring_service.check_service_health(session, svc)
            icon = "🟢 UP" if res["is_up"] else "🔴 DOWN"
            lines.append(
                f"• {icon} *{svc.name}* — HTTP {res['status_code']} ({res['response_ms']}ms)"
            )
        await message.answer("\n".join(lines), parse_mode="Markdown")
        return

    if lower.startswith("task ") and "|" in arg:
        proj_name, title = [p.strip() for p in arg[5:].split("|", maxsplit=1)]
        proj = await dev_service.get_project_by_name(
            session, user_id=db_user.id, name=proj_name
        )
        if proj is None:
            proj = await dev_service.add_project(
                session, user_id=db_user.id, name=proj_name
            )
        pt = await dev_service.add_project_task(
            session, user_id=db_user.id, project_id=proj.id, title=title
        )
        await message.answer(f"🛠 Added dev task [#{pt.id}] to *{proj.name}*: {pt.title}", parse_mode="Markdown")
        return

    if lower.startswith("error ") and "|" in arg:
        proj_name, err_text = [p.strip() for p in arg[6:].split("|", maxsplit=1)]
        proj = await dev_service.save_project_error_note(
            session, user_id=db_user.id, project_name=proj_name, error_text=err_text
        )
        await message.answer(f"🐞 Saved error note under *{proj.name}*.", parse_mode="Markdown")
        return

    if lower.startswith("github "):
        repo = arg[7:].strip()
        info = await dev_service.fetch_github_repo_info(repo)
        if "error" in info:
            await message.answer(f"❌ {info['error']}")
        else:
            await message.answer(
                f"🐙 *{info['full_name']}*\n"
                f"• Branch: `{info['default_branch']}`\n"
                f"• Stars: {info['stargazers_count']} | Open Issues: {info['open_issues_count']}\n"
                f"• Last Push: {info['pushed_at']}",
                parse_mode="Markdown",
            )
        return

    result = await _orchestrator.handle_message(session, user=db_user, text=arg)
    await message.answer(result.reply_text)
    for pending in result.pending_confirmations:
        await message.answer(
            f"⚠️ {pending.summary}",
            reply_markup=confirmation_keyboard(pending.id),
        )
