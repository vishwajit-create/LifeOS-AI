"""Study Assistant agent helpers: study progress, timetables, and viva/MCQ formatting."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.services import study_service

STUDY_INSTRUCTIONS = (
    "Study Assistant: manage subjects, chapters, study notes, exam dates, dynamic revision "
    "plans based on unfinished chapters, and explain concepts clearly in English or Hindi. "
    "Generate MCQs and viva questions when asked."
)


async def get_formatted_progress(
    session: AsyncSession, *, user_id: int, subject_name: str | None = None
) -> str:
    """Format academic subject and chapter completion summary."""
    progress = await study_service.get_study_progress(
        session, user_id=user_id, subject_name=subject_name
    )
    if not progress:
        return "📚 No subjects added yet. Try: `/study add DBMS`"

    lines = ["📚 *Study Progress*"]
    for item in progress:
        lines.append(
            f"\n*{item['subject_name']}* — {item['completed_chapters']}/{item['total_chapters']} chapters ({item['completion_pct']}%)"
        )
        for ch in item["pending_chapters"][:8]:
            lines.append(f"  ⬜ [{ch['id']}] {ch['title']}")
        if not item["pending_chapters"] and item["total_chapters"] > 0:
            lines.append("  ✅ All chapters completed!")
    return "\n".join(lines)


def format_study_plan_text(plan: dict) -> str:
    """Render dynamic study plan dictionary for Telegram."""
    if not plan["subjects"]:
        return "No subjects found to build a plan. Add a subject and chapters first."
    lines = [
        f"🗓 *{plan['days']}-Day Study Plan* ({plan['unfinished_count']} unfinished chapters)"
    ]
    for day in plan["schedule"]:
        lines.append(f"\n*Day {day['day']} ({day['date']}):*")
        if day["items"]:
            for item in day["items"]:
                lines.append(f"  • {item['subject']}: {item['chapter']}")
        else:
            lines.append("  • Light revision & practice")
    return "\n".join(lines)
