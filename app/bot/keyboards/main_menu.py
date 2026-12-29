"""Telegram Reply and Inline keyboards for LifeOS AI."""

from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)


def main_menu_keyboard() -> ReplyKeyboardMarkup:
    """Persistent bottom menu matching the LifeOS AI interface blueprint."""
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="My Day"), KeyboardButton(text="Study")],
            [KeyboardButton(text="Developer"), KeyboardButton(text="Finance")],
            [KeyboardButton(text="Reminders"), KeyboardButton(text="Ask AI")],
        ],
        resize_keyboard=True,
        input_field_placeholder="Message LifeOS AI in English or Hindi...",
    )


def confirmation_keyboard(confirmation_id: int) -> InlineKeyboardMarkup:
    """Approve/Cancel inline keyboard for sensitive or financial actions."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Approve",
                    callback_data=f"confirm:approve:{confirmation_id}",
                ),
                InlineKeyboardButton(
                    text="❌ Cancel",
                    callback_data=f"confirm:reject:{confirmation_id}",
                ),
            ]
        ]
    )
