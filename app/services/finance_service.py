"""Money Manager service: atomic NUMERIC finance ledger, budgets, lent/borrowed, reports & charts."""

import io
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from sqlalchemy import and_, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Budget, Expense, Income, LentBorrowed, Transaction
from app.services.timezone_utils import current_month_str, get_zone, utc_now


def _to_decimal(amount: Decimal | int | float | str) -> Decimal:
    """Convert numeric value strictly to 2-decimal Decimal."""
    val = Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if val <= Decimal("0.00"):
        raise ValueError("Amount must be greater than zero.")
    return val


def _month_bounds_utc(month: str, tz_name: str = "Asia/Kolkata") -> tuple[datetime, datetime]:
    """Return [start_utc, end_utc) for a YYYY-MM string in user's timezone."""
    year, mon = map(int, month.split("-"))
    zone = get_zone(tz_name)
    start_local = datetime(year, mon, 1, 0, 0, 0, tzinfo=zone)
    if mon == 12:
        end_local = datetime(year + 1, 1, 1, 0, 0, 0, tzinfo=zone)
    else:
        end_local = datetime(year, mon + 1, 1, 0, 0, 0, tzinfo=zone)
    return start_local.astimezone(timezone.utc), end_local.astimezone(timezone.utc)


async def record_expense(
    session: AsyncSession,
    *,
    user_id: int,
    amount: Decimal | int | float | str,
    category: str = "other",
    description: str | None = None,
    currency: str = "INR",
    tz_name: str = "Asia/Kolkata",
) -> dict:
    """Atomically create Expense + Transaction ledger row and evaluate budget alert."""
    dec_amount = _to_decimal(amount)
    clean_cat = category.strip().lower() or "other"
    now = utc_now()

    expense = Expense(
        user_id=user_id,
        amount=dec_amount,
        currency=currency,
        category=clean_cat,
        description=description,
        spent_at=now,
    )
    session.add(expense)
    await session.flush()

    tx = Transaction(
        user_id=user_id,
        tx_type="expense",
        reference_table="expenses",
        reference_id=expense.id,
        amount=dec_amount,
        currency=currency,
        category_or_party=clean_cat,
        note=description,
        occurred_at=now,
    )
    session.add(tx)
    await session.flush()

    budget_alert = await _check_budget_threshold(
        session, user_id=user_id, category=clean_cat, tz_name=tz_name
    )
    return {
        "expense_id": expense.id,
        "amount": str(dec_amount),
        "currency": currency,
        "category": clean_cat,
        "description": description,
        "budget_alert": budget_alert,
    }


async def record_income(
    session: AsyncSession,
    *,
    user_id: int,
    amount: Decimal | int | float | str,
    source: str = "other",
    description: str | None = None,
    currency: str = "INR",
) -> dict:
    """Atomically create Income + Transaction ledger row."""
    dec_amount = _to_decimal(amount)
    clean_src = source.strip().lower() or "other"
    now = utc_now()

    inc = Income(
        user_id=user_id,
        amount=dec_amount,
        currency=currency,
        source=clean_src,
        description=description,
        received_at=now,
    )
    session.add(inc)
    await session.flush()

    tx = Transaction(
        user_id=user_id,
        tx_type="income",
        reference_table="income",
        reference_id=inc.id,
        amount=dec_amount,
        currency=currency,
        category_or_party=clean_src,
        note=description,
        occurred_at=now,
    )
    session.add(tx)
    await session.flush()

    return {
        "income_id": inc.id,
        "amount": str(dec_amount),
        "currency": currency,
        "source": clean_src,
    }


async def update_expense(
    session: AsyncSession,
    *,
    user_id: int,
    expense_id: int,
    amount: Decimal | int | float | str | None = None,
    category: str | None = None,
    description: str | None = None,
) -> Expense | None:
    """Update an expense and its corresponding transaction record."""
    stmt = select(Expense).where(Expense.id == expense_id, Expense.user_id == user_id)
    exp = (await session.execute(stmt)).scalar_one_or_none()
    if exp is None:
        return None
    if amount is not None:
        exp.amount = _to_decimal(amount)
    if category is not None:
        exp.category = category.strip().lower() or exp.category
    if description is not None:
        exp.description = description

    tx_stmt = select(Transaction).where(
        Transaction.user_id == user_id,
        Transaction.reference_table == "expenses",
        Transaction.reference_id == exp.id,
    )
    tx = (await session.execute(tx_stmt)).scalar_one_or_none()
    if tx is not None:
        tx.amount = exp.amount
        tx.category_or_party = exp.category
        tx.note = exp.description
    await session.flush()
    return exp


async def delete_expense(
    session: AsyncSession, *, user_id: int, expense_id: int
) -> bool:
    """Delete an expense and its ledger transaction."""
    res = await session.execute(
        delete(Expense).where(Expense.id == expense_id, Expense.user_id == user_id)
    )
    await session.execute(
        delete(Transaction).where(
            Transaction.user_id == user_id,
            Transaction.reference_table == "expenses",
            Transaction.reference_id == expense_id,
        )
    )
    return (res.rowcount or 0) > 0


async def set_budget(
    session: AsyncSession,
    *,
    user_id: int,
    limit_amount: Decimal | int | float | str,
    category: str = "overall",
    month: str | None = None,
    alert_threshold_pct: int = 80,
    tz_name: str = "Asia/Kolkata",
) -> Budget:
    """Create or update monthly budget."""
    target_month = month or current_month_str(tz_name)
    clean_cat = category.strip().lower() or "overall"
    dec_limit = _to_decimal(limit_amount)

    stmt = select(Budget).where(
        Budget.user_id == user_id,
        Budget.month == target_month,
        Budget.category == clean_cat,
    )
    budget = (await session.execute(stmt)).scalar_one_or_none()
    if budget is None:
        budget = Budget(
            user_id=user_id,
            month=target_month,
            category=clean_cat,
            limit_amount=dec_limit,
            alert_threshold_pct=max(1, min(100, alert_threshold_pct)),
            alert_sent=False,
        )
        session.add(budget)
    else:
        budget.limit_amount = dec_limit
        budget.alert_threshold_pct = max(1, min(100, alert_threshold_pct))
        budget.alert_sent = False
    await session.flush()
    return budget


async def _check_budget_threshold(
    session: AsyncSession, *, user_id: int, category: str, tz_name: str
) -> str | None:
    """Check category and overall budgets for the current month and emit warning once."""
    month = current_month_str(tz_name)
    start_utc, end_utc = _month_bounds_utc(month, tz_name)

    budgets = list(
        (
            await session.execute(
                select(Budget).where(
                    Budget.user_id == user_id,
                    Budget.month == month,
                    Budget.category.in_([category, "overall"]),
                )
            )
        )
        .scalars()
        .all()
    )

    warnings = []
    for b in budgets:
        exp_stmt = select(func.coalesce(func.sum(Expense.amount), 0)).where(
            Expense.user_id == user_id,
            Expense.spent_at >= start_utc,
            Expense.spent_at < end_utc,
        )
        if b.category != "overall":
            exp_stmt = exp_stmt.where(Expense.category == b.category)
        spent = Decimal(str((await session.execute(exp_stmt)).scalar_one() or 0))
        pct = (spent / b.limit_amount) * Decimal("100") if b.limit_amount > 0 else Decimal("0")
        if pct >= Decimal(b.alert_threshold_pct) and not b.alert_sent:
            b.alert_sent = True
            await session.flush()
            warnings.append(
                f"Budget alert ({b.category}): spent ₹{spent:.2f} / ₹{b.limit_amount:.2f} ({pct:.0f}%)"
            )
    return " | ".join(warnings) if warnings else None


async def record_lent_borrowed(
    session: AsyncSession,
    *,
    user_id: int,
    direction: str,
    person_name: str,
    amount: Decimal | int | float | str,
    note: str | None = None,
) -> LentBorrowed:
    """Record lent or borrowed money."""
    clean_dir = direction.strip().lower()
    if clean_dir not in {"lent", "borrowed"}:
        raise ValueError("direction must be 'lent' or 'borrowed'")
    dec_amount = _to_decimal(amount)
    now = utc_now()

    record = LentBorrowed(
        user_id=user_id,
        direction=clean_dir,
        person_name=person_name.strip(),
        amount=dec_amount,
        note=note,
        status="open",
    )
    session.add(record)
    await session.flush()

    session.add(
        Transaction(
            user_id=user_id,
            tx_type=clean_dir,
            reference_table="lent_borrowed",
            reference_id=record.id,
            amount=dec_amount,
            currency="INR",
            category_or_party=person_name.strip(),
            note=note,
            occurred_at=now,
        )
    )
    await session.flush()
    return record


async def settle_lent_borrowed(
    session: AsyncSession, *, user_id: int, record_id: int
) -> LentBorrowed | None:
    """Mark a lent/borrowed record as settled."""
    stmt = select(LentBorrowed).where(
        LentBorrowed.id == record_id, LentBorrowed.user_id == user_id
    )
    rec = (await session.execute(stmt)).scalar_one_or_none()
    if rec is None:
        return None
    rec.status = "settled"
    rec.settled_at = utc_now()
    await session.flush()
    return rec


async def get_balance_summary(
    session: AsyncSession, *, user_id: int, tz_name: str = "Asia/Kolkata"
) -> dict:
    """Compute lifetime balance, current month income/expense, and open lent/borrowed."""
    total_income = Decimal(
        str(
            (
                await session.execute(
                    select(func.coalesce(func.sum(Income.amount), 0)).where(
                        Income.user_id == user_id
                    )
                )
            ).scalar_one()
            or 0
        )
    )
    total_expense = Decimal(
        str(
            (
                await session.execute(
                    select(func.coalesce(func.sum(Expense.amount), 0)).where(
                        Expense.user_id == user_id
                    )
                )
            ).scalar_one()
            or 0
        )
    )

    month = current_month_str(tz_name)
    start_utc, end_utc = _month_bounds_utc(month, tz_name)

    month_income = Decimal(
        str(
            (
                await session.execute(
                    select(func.coalesce(func.sum(Income.amount), 0)).where(
                        and_(
                            Income.user_id == user_id,
                            Income.received_at >= start_utc,
                            Income.received_at < end_utc,
                        )
                    )
                )
            ).scalar_one()
            or 0
        )
    )
    month_expense = Decimal(
        str(
            (
                await session.execute(
                    select(func.coalesce(func.sum(Expense.amount), 0)).where(
                        and_(
                            Expense.user_id == user_id,
                            Expense.spent_at >= start_utc,
                            Expense.spent_at < end_utc,
                        )
                    )
                )
            ).scalar_one()
            or 0
        )
    )

    open_lb = list(
        (
            await session.execute(
                select(LentBorrowed).where(
                    LentBorrowed.user_id == user_id, LentBorrowed.status == "open"
                )
            )
        )
        .scalars()
        .all()
    )
    lent_open = sum((r.amount for r in open_lb if r.direction == "lent"), Decimal("0.00"))
    borrowed_open = sum(
        (r.amount for r in open_lb if r.direction == "borrowed"), Decimal("0.00")
    )

    return {
        "month": month,
        "net_balance": str((total_income - total_expense).quantize(Decimal("0.01"))),
        "month_income": str(month_income.quantize(Decimal("0.01"))),
        "month_expense": str(month_expense.quantize(Decimal("0.01"))),
        "lent_open": str(lent_open.quantize(Decimal("0.01"))),
        "borrowed_open": str(borrowed_open.quantize(Decimal("0.01"))),
        "open_records": [
            {
                "id": r.id,
                "direction": r.direction,
                "person": r.person_name,
                "amount": str(r.amount),
            }
            for r in open_lb
        ],
    }


async def get_monthly_report(
    session: AsyncSession,
    *,
    user_id: int,
    month: str | None = None,
    tz_name: str = "Asia/Kolkata",
) -> dict:
    """Return category breakdown and budget utilization for a month."""
    target_month = month or current_month_str(tz_name)
    start_utc, end_utc = _month_bounds_utc(target_month, tz_name)

    expenses = list(
        (
            await session.execute(
                select(Expense).where(
                    Expense.user_id == user_id,
                    Expense.spent_at >= start_utc,
                    Expense.spent_at < end_utc,
                )
            )
        )
        .scalars()
        .all()
    )
    by_cat: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
    for e in expenses:
        by_cat[e.category] += e.amount

    total_spent = sum(by_cat.values(), Decimal("0.00"))

    month_income = Decimal(
        str(
            (
                await session.execute(
                    select(func.coalesce(func.sum(Income.amount), 0)).where(
                        Income.user_id == user_id,
                        Income.received_at >= start_utc,
                        Income.received_at < end_utc,
                    )
                )
            ).scalar_one()
            or 0
        )
    )

    budgets = list(
        (
            await session.execute(
                select(Budget).where(
                    Budget.user_id == user_id, Budget.month == target_month
                )
            )
        )
        .scalars()
        .all()
    )

    return {
        "month": target_month,
        "total_income": str(month_income.quantize(Decimal("0.01"))),
        "total_expense": str(total_spent.quantize(Decimal("0.01"))),
        "savings": str((month_income - total_spent).quantize(Decimal("0.01"))),
        "by_category": {k: str(v.quantize(Decimal("0.01"))) for k, v in sorted(by_cat.items())},
        "budgets": [
            {"category": b.category, "limit": str(b.limit_amount)} for b in budgets
        ],
    }


def generate_spending_chart_png(report: dict) -> bytes | None:
    """Render an in-memory PNG bar chart of spending by category."""
    by_cat: dict[str, str] = report.get("by_category", {})
    if not by_cat:
        return None

    categories = list(by_cat.keys())
    values = [float(by_cat[k]) for k in categories]

    fig, ax = plt.subplots(figsize=(6.5, 4.0), dpi=140)
    bars = ax.bar(categories, values, color="#3b82f6")
    ax.set_title(f"LifeOS Spending Report ({report.get('month', '')})")
    ax.set_ylabel("Amount (INR)")
    ax.tick_params(axis="x", rotation=25)
    for bar, val in zip(bars, values):
        ax.text(
            bar.get_x() + bar.get_width() / 2,
            bar.get_height(),
            f"₹{val:.0f}",
            ha="center",
            va="bottom",
            fontsize=8,
        )
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    buf.seek(0)
    return buf.read()
