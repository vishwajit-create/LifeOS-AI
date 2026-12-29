"""Money Manager tests: Decimal precision, budgets, lent/borrowed, reports & charts."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import User
from app.services import finance_service


@pytest.mark.asyncio
async def test_finance_transactions_budget_and_chart(
    db_session: AsyncSession, admin_user: User
):
    await finance_service.set_budget(
        db_session,
        user_id=admin_user.id,
        limit_amount=500,
        category="food",
        alert_threshold_pct=80,
    )
    await finance_service.record_income(
        db_session, user_id=admin_user.id, amount="5000.00", source="scholarship"
    )
    exp1 = await finance_service.record_expense(
        db_session,
        user_id=admin_user.id,
        amount="100.50",
        category="food",
        description="Lunch",
    )
    assert exp1["budget_alert"] is None

    # Crossing 80% of 500 -> triggers budget alert
    exp2 = await finance_service.record_expense(
        db_session,
        user_id=admin_user.id,
        amount="350.00",
        category="food",
        description="Dinner",
    )
    assert exp2["budget_alert"] is not None
    assert "Budget alert" in exp2["budget_alert"]

    lb = await finance_service.record_lent_borrowed(
        db_session,
        user_id=admin_user.id,
        direction="lent",
        person_name="Rahul",
        amount=500,
    )
    balance = await finance_service.get_balance_summary(db_session, user_id=admin_user.id)
    assert balance["net_balance"] == "4549.50"
    assert balance["lent_open"] == "500.00"

    await finance_service.settle_lent_borrowed(
        db_session, user_id=admin_user.id, record_id=lb.id
    )
    balance_after = await finance_service.get_balance_summary(
        db_session, user_id=admin_user.id
    )
    assert balance_after["lent_open"] == "0.00"

    report = await finance_service.get_monthly_report(db_session, user_id=admin_user.id)
    assert report["by_category"]["food"] == "450.50"
    chart_png = finance_service.generate_spending_chart_png(report)
    assert chart_png is not None
    assert chart_png[:4] == b"\x89PNG"
