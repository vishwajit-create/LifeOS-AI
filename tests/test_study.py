"""Study assistant tests: subjects, chapters, progress %, and dynamic study plan."""

from datetime import timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import User
from app.services import study_service
from app.services.timezone_utils import utc_now


@pytest.mark.asyncio
async def test_study_progress_and_dynamic_plan(
    db_session: AsyncSession, admin_user: User
):
    subj = await study_service.add_subject(
        db_session, user_id=admin_user.id, name="Database Management Systems"
    )
    ch1 = await study_service.add_chapter(
        db_session, user_id=admin_user.id, subject_id=subj.id, title="ER Model"
    )
    await study_service.add_chapter(
        db_session, user_id=admin_user.id, subject_id=subj.id, title="Normalization"
    )
    await study_service.add_chapter(
        db_session, user_id=admin_user.id, subject_id=subj.id, title="Transactions & Concurrency"
    )
    await study_service.complete_chapter(
        db_session, user_id=admin_user.id, chapter_id=ch1.id
    )

    progress = await study_service.get_study_progress(
        db_session, user_id=admin_user.id, subject_name="Database"
    )
    assert len(progress) == 1
    assert progress[0]["completed_chapters"] == 1
    assert progress[0]["total_chapters"] == 3
    assert progress[0]["completion_pct"] == 33.3

    plan = await study_service.build_dynamic_study_plan(
        db_session, user_id=admin_user.id, subject_name="Database", days=2
    )
    assert plan["unfinished_count"] == 2
    assert len(plan["schedule"]) == 2

    note = await study_service.save_note(
        db_session,
        user_id=admin_user.id,
        subject_id=subj.id,
        title="BCNF Rule",
        content="Every determinant must be a candidate key.",
    )
    assert note.id is not None

    exam = await study_service.add_exam(
        db_session,
        user_id=admin_user.id,
        subject_id=subj.id,
        title="DBMS Endsem",
        exam_at=utc_now() + timedelta(days=5),
    )
    exams = await study_service.list_upcoming_exams(db_session, user_id=admin_user.id)
    assert any(e.id == exam.id for e in exams)
