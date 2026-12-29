"""Money Manager Telegram handlers."""

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import BufferedInputFile, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.finance_agent import format_balance_text, format_monthly_report_text
from app.database.models import User
from app.services import finance_service, user_service

router = Router(name="finance")


@router.message(F.text == "Finance")
async def btn_finance(message: Message, session: AsyncSession, db_user: User) -> None:
    prefs = await user_service.get_preferences(session, user_id=db_user.id)
    summary = await finance_service.get_balance_summary(
        session, user_id=db_user.id, tz_name=prefs.timezone
    )
    text = format_balance_text(summary) + (
        "\n\n*Commands:*\n"
        "• `/expense <amount> <category> [note]`\n"
        "• `/income <amount> <source> [note]`\n"
        "• `/lent <amount> <person>` | `/borrowed <amount> <person>`\n"
        "• `/budget <amount> [category]` | `/monthly_report`"
    )
    await message.answer(text, parse_mode="Markdown")


@router.message(Command("expense"))
async def cmd_expense(message: Message, session: AsyncSession, db_user: User) -> None:
    tokens = (message.text or "").split(maxsplit=3)
    if len(tokens) < 3:
        await message.answer("Usage: `/expense <amount> <category> [description]`")
        return
    prefs = await user_service.get_preferences(session, user_id=db_user.id)
    try:
        res = await finance_service.record_expense(
            session,
            user_id=db_user.id,
            amount=tokens[1],
            category=tokens[2],
            description=tokens[3] if len(tokens) > 3 else None,
            tz_name=prefs.timezone,
        )
    except Exception as exc:
        await message.answer(f"❌ Invalid expense: {exc}")
        return

    msg = f"💸 Recorded expense [#{res['expense_id']}]: ₹{res['amount']} ({res['category']})"
    if res.get("budget_alert"):
        msg += f"\n⚠️ {res['budget_alert']}"
    await message.answer(msg)


@router.message(Command("income"))
async def cmd_income(message: Message, session: AsyncSession, db_user: User) -> None:
    tokens = (message.text or "").split(maxsplit=3)
    if len(tokens) < 3:
        await message.answer("Usage: `/income <amount> <source> [description]`")
        return
    try:
        res = await finance_service.record_income(
            session,
            user_id=db_user.id,
            amount=tokens[1],
            source=tokens[2],
            description=tokens[3] if len(tokens) > 3 else None,
        )
    except Exception as exc:
        await message.answer(f"❌ Invalid income: {exc}")
        return
    await message.answer(f"💵 Recorded income [#{res['income_id']}]: ₹{res['amount']} ({res['source']})")


@router.message(Command("lent", "borrowed"))
async def cmd_lent_borrowed(
    message: Message, session: AsyncSession, db_user: User
) -> None:
    tokens = (message.text or "").split(maxsplit=3)
    direction = tokens[0].lstrip("/").lower()
    if len(tokens) < 3:
        await message.answer(f"Usage: `/{direction} <amount> <person_name> [note]`")
        return
    try:
        rec = await finance_service.record_lent_borrowed(
            session,
            user_id=db_user.id,
            direction=direction,
            amount=tokens[1],
            person_name=tokens[2],
            note=tokens[3] if len(tokens) > 3 else None,
        )
    except Exception as exc:
        await message.answer(f"❌ {exc}")
        return
    await message.answer(
        f"🤝 Recorded {rec.direction} [#{rec.id}]: ₹{rec.amount} ({rec.person_name})"
    )


@router.message(Command("budget"))
async def cmd_budget(message: Message, session: AsyncSession, db_user: User) -> None:
    tokens = (message.text or "").split(maxsplit=2)
    if len(tokens) < 2:
        await message.answer("Usage: `/budget <monthly_limit> [category]`")
        return
    prefs = await user_service.get_preferences(session, user_id=db_user.id)
    category = tokens[2] if len(tokens) > 2 else "overall"
    try:
        b = await finance_service.set_budget(
            session,
            user_id=db_user.id,
            limit_amount=tokens[1],
            category=category,
            tz_name=prefs.timezone,
        )
    except Exception as exc:
        await message.answer(f"❌ {exc}")
        return
    await message.answer(
        f"🎯 Set {b.month} budget for *{b.category}*: ₹{b.limit_amount}",
        parse_mode="Markdown",
    )


@router.message(Command("balance"))
async def cmd_balance(message: Message, session: AsyncSession, db_user: User) -> None:
    prefs = await user_service.get_preferences(session, user_id=db_user.id)
    summary = await finance_service.get_balance_summary(
        session, user_id=db_user.id, tz_name=prefs.timezone
    )
    await message.answer(format_balance_text(summary), parse_mode="Markdown")


@router.message(Command("monthly_report"))
async def cmd_monthly_report(
    message: Message, session: AsyncSession, db_user: User
) -> None:
    prefs = await user_service.get_preferences(session, user_id=db_user.id)
    report = await finance_service.get_monthly_report(
        session, user_id=db_user.id, tz_name=prefs.timezone
    )
    await message.answer(format_monthly_report_text(report), parse_mode="Markdown")
    chart_bytes = finance_service.generate_spending_chart_png(report)
    if chart_bytes:
        await message.answer_photo(
            photo=BufferedInputFile(chart_bytes, filename="spending_chart.png"),
            caption=f"Spending Chart ({report['month']})",
        )
