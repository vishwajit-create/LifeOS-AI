"""Money Manager agent helpers."""

FINANCE_INSTRUCTIONS = (
    "Money Manager: record expenses, income, monthly budgets, and lent/borrowed money; "
    "provide balance and monthly financial reports. If amount or category is ambiguous, ask "
    "for clarification. Require explicit confirmation before editing or deleting financial records."
)


def format_balance_text(summary: dict) -> str:
    """Format balance summary for Telegram."""
    lines = [
        f"💰 *Finance Summary ({summary['month']})*",
        f"• Net Balance: ₹{summary['net_balance']}",
        f"• Month Income: ₹{summary['month_income']}",
        f"• Month Expense: ₹{summary['month_expense']}",
        f"• Lent (Open): ₹{summary['lent_open']}",
        f"• Borrowed (Open): ₹{summary['borrowed_open']}",
    ]
    if summary.get("open_records"):
        lines.append("\n*Open Lent/Borrowed:*")
        for rec in summary["open_records"][:10]:
            lines.append(
                f"  • [{rec['id']}] {rec['direction'].title()} ₹{rec['amount']} ({rec['person']})"
            )
    return "\n".join(lines)


def format_monthly_report_text(report: dict) -> str:
    """Format monthly category report for Telegram."""
    lines = [
        f"📊 *Monthly Financial Report ({report['month']})*",
        f"• Total Income: ₹{report['total_income']}",
        f"• Total Expense: ₹{report['total_expense']}",
        f"• Net Savings: ₹{report['savings']}",
        "\n*Spending by Category:*",
    ]
    if report["by_category"]:
        for cat, amt in report["by_category"].items():
            lines.append(f"  • {cat.title()}: ₹{amt}")
    else:
        lines.append("  • No expenses recorded this month")

    if report["budgets"]:
        lines.append("\n*Monthly Budgets:*")
        for b in report["budgets"]:
            lines.append(f"  • {b['category'].title()}: ₹{b['limit']}")
    return "\n".join(lines)
