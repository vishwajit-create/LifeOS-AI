"""Study Assistant service: subjects, chapters, study sessions, exams, notes, and timetables."""

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Chapter, Exam, Note, StudySession, Subject
from app.services.timezone_utils import to_user_tz, utc_now


async def add_subject(
    session: AsyncSession,
    *,
    user_id: int,
    name: str,
    code: str | None = None,
    description: str | None = None,
    target_hours: int = 20,
) -> Subject:
    """Create or return an existing subject by name (case-insensitive)."""
    stmt = select(Subject).where(
        Subject.user_id == user_id, Subject.name.ilike(name.strip())
    )
    existing = (await session.execute(stmt)).scalar_one_or_none()
    if existing is not None:
        return existing
    subject = Subject(
        user_id=user_id,
        name=name.strip(),
        code=code,
        description=description,
        target_hours=max(1, target_hours),
    )
    session.add(subject)
    await session.flush()
    return subject


async def list_subjects(session: AsyncSession, *, user_id: int) -> list[Subject]:
    """List all subjects for a user."""
    stmt = select(Subject).where(Subject.user_id == user_id).order_by(Subject.name.asc())
    return list((await session.execute(stmt)).scalars().all())


async def get_subject_by_name(
    session: AsyncSession, *, user_id: int, name: str
) -> Subject | None:
    """Find subject by partial or exact case-insensitive name."""
    stmt = select(Subject).where(
        Subject.user_id == user_id, Subject.name.ilike(f"%{name.strip()}%")
    )
    return (await session.execute(stmt)).scalars().first()


async def add_chapter(
    session: AsyncSession,
    *,
    user_id: int,
    subject_id: int,
    title: str,
    order_index: int | None = None,
) -> Chapter:
    """Add a chapter to a subject."""
    if order_index is None:
        existing = list(
            (
                await session.execute(
                    select(Chapter).where(
                        Chapter.user_id == user_id, Chapter.subject_id == subject_id
                    )
                )
            )
            .scalars()
            .all()
        )
        order_index = len(existing) + 1

    chapter = Chapter(
        user_id=user_id,
        subject_id=subject_id,
        title=title.strip(),
        order_index=order_index,
        is_completed=False,
    )
    session.add(chapter)
    await session.flush()
    return chapter


async def complete_chapter(
    session: AsyncSession, *, user_id: int, chapter_id: int
) -> Chapter | None:
    """Mark a chapter as completed."""
    stmt = select(Chapter).where(
        Chapter.id == chapter_id, Chapter.user_id == user_id
    )
    chapter = (await session.execute(stmt)).scalar_one_or_none()
    if chapter is None:
        return None
    chapter.is_completed = True
    chapter.completed_at = utc_now()
    await session.flush()
    return chapter


async def log_study_session(
    session: AsyncSession,
    *,
    user_id: int,
    subject_id: int,
    duration_minutes: int,
    chapter_id: int | None = None,
    notes: str | None = None,
) -> StudySession:
    """Log completed study session."""
    entry = StudySession(
        user_id=user_id,
        subject_id=subject_id,
        chapter_id=chapter_id,
        duration_minutes=max(1, duration_minutes),
        notes=notes,
    )
    session.add(entry)
    await session.flush()
    return entry


async def save_note(
    session: AsyncSession,
    *,
    user_id: int,
    title: str,
    content: str,
    subject_id: int | None = None,
    tags: str | None = None,
) -> Note:
    """Save study note or important question."""
    note = Note(
        user_id=user_id,
        subject_id=subject_id,
        title=title.strip(),
        content=content.strip(),
        tags=tags,
    )
    session.add(note)
    await session.flush()
    return note


async def list_notes(
    session: AsyncSession, *, user_id: int, subject_id: int | None = None, limit: int = 20
) -> list[Note]:
    """List saved notes."""
    stmt = select(Note).where(Note.user_id == user_id)
    if subject_id is not None:
        stmt = stmt.where(Note.subject_id == subject_id)
    stmt = stmt.order_by(Note.created_at.desc()).limit(limit)
    return list((await session.execute(stmt)).scalars().all())


async def add_exam(
    session: AsyncSession,
    *,
    user_id: int,
    title: str,
    exam_at: datetime,
    subject_id: int | None = None,
    syllabus: str | None = None,
    location: str | None = None,
) -> Exam:
    """Add an upcoming exam."""
    exam = Exam(
        user_id=user_id,
        subject_id=subject_id,
        title=title.strip(),
        exam_at=exam_at,
        syllabus=syllabus,
        location=location,
    )
    session.add(exam)
    await session.flush()
    return exam


async def list_upcoming_exams(
    session: AsyncSession, *, user_id: int, within_days: int = 60
) -> list[Exam]:
    """List upcoming exams within window."""
    now = utc_now()
    cutoff = now + timedelta(days=within_days)
    stmt = (
        select(Exam)
        .where(
            Exam.user_id == user_id,
            Exam.exam_at >= now,
            Exam.exam_at <= cutoff,
        )
        .order_by(Exam.exam_at.asc())
    )
    return list((await session.execute(stmt)).scalars().all())


async def get_study_progress(
    session: AsyncSession, *, user_id: int, subject_name: str | None = None
) -> list[dict]:
    """Return per-subject chapter completion stats and unfinished chapters."""
    subjects = await list_subjects(session, user_id=user_id)
    if subject_name:
        needle = subject_name.strip().lower()
        subjects = [s for s in subjects if needle in s.name.lower()]

    progress = []
    for subj in subjects:
        chapters = list(
            (
                await session.execute(
                    select(Chapter)
                    .where(Chapter.user_id == user_id, Chapter.subject_id == subj.id)
                    .order_by(Chapter.order_index.asc())
                )
            )
            .scalars()
            .all()
        )
        total = len(chapters)
        done = sum(1 for c in chapters if c.is_completed)
        pct = round((done / total) * 100, 1) if total > 0 else 0.0
        progress.append(
            {
                "subject_id": subj.id,
                "subject_name": subj.name,
                "total_chapters": total,
                "completed_chapters": done,
                "completion_pct": pct,
                "pending_chapters": [
                    {"id": c.id, "title": c.title} for c in chapters if not c.is_completed
                ],
            }
        )
    return progress


async def build_dynamic_study_plan(
    session: AsyncSession,
    *,
    user_id: int,
    subject_name: str | None = None,
    days: int = 7,
    tz_name: str = "Asia/Kolkata",
) -> dict:
    """Distribute unfinished chapters across the requested number of days."""
    progress = await get_study_progress(
        session, user_id=user_id, subject_name=subject_name
    )
    pending_items: list[dict] = []
    for item in progress:
        for ch in item["pending_chapters"]:
            pending_items.append(
                {
                    "subject": item["subject_name"],
                    "chapter_id": ch["id"],
                    "chapter": ch["title"],
                }
            )

    days = max(1, min(30, days))
    start_date = to_user_tz(utc_now(), tz_name).date()
    schedule: list[dict] = []
    for idx in range(days):
        day_date = start_date + timedelta(days=idx)
        assigned = [
            pending_items[i]
            for i in range(idx, len(pending_items), days)
        ]
        if not assigned and pending_items:
            assigned = [{"subject": item["subject_name"], "chapter": "Revision & Practice MCQs"} for item in progress[:1]]
        schedule.append(
            {
                "day": idx + 1,
                "date": day_date.isoformat(),
                "items": assigned,
            }
        )

    return {
        "days": days,
        "subjects": [p["subject_name"] for p in progress],
        "unfinished_count": len(pending_items),
        "schedule": schedule,
    }
