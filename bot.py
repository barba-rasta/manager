#!/usr/bin/env python3
"""Bot de Telegram administrativo; requiere TELEGRAM_TOKEN y MANAGER_ADMIN_ID."""
from __future__ import annotations

import asyncio
import logging
import os
from functools import wraps
from pathlib import Path
from typing import Any, Callable

from dotenv import load_dotenv
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

from key_store import KeyStore


ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
LOGGER = logging.getLogger("manager.bot")
PENDING_KEY = "pending_key_action"
STORE: KeyStore | None = None


def admin_id() -> int:
    value = os.getenv("MANAGER_ADMIN_ID", "").strip()
    try:
        parsed = int(value)
    except ValueError as exc:
        raise RuntimeError("Configura MANAGER_ADMIN_ID con tu ID numérico de Telegram.") from exc
    if parsed <= 0:
        raise RuntimeError("MANAGER_ADMIN_ID debe ser un ID numérico positivo.")
    return parsed


def admin_only(function: Callable[..., Any]) -> Callable[..., Any]:
    @wraps(function)
    async def wrapped(update: Update, context: ContextTypes.DEFAULT_TYPE, *args: Any, **kwargs: Any):
        user = update.effective_user
        if user is None or user.id != admin_id():
            if update.callback_query:
                await update.callback_query.answer("Acceso denegado.", show_alert=True)
            elif update.effective_message:
                await update.effective_message.reply_text("No tienes permiso para usar este bot.")
            return ConversationHandler.END
        return await function(update, context, *args, **kwargs)
    return wrapped


def store() -> KeyStore:
    global STORE
    if STORE is None:
        STORE = KeyStore()
    return STORE


def menu_markup() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("Generar clave", callback_data="generate"), InlineKeyboardButton("Listar claves", callback_data="list")],
        [InlineKeyboardButton("Verificar", callback_data="verify"), InlineKeyboardButton("Revocar", callback_data="revoke")],
        [InlineKeyboardButton("Estadísticas", callback_data="stats"), InlineKeyboardButton("Respaldo", callback_data="backup")],
    ])


@admin_only
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data.clear()
    await update.effective_message.reply_text(
        "Administrador de claves listo. Elige una acción:", reply_markup=menu_markup()
    )


@admin_only
async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    action = query.data
    if action in {"verify", "revoke"}:
        context.user_data[PENDING_KEY] = action
        verb = "verificar" if action == "verify" else "revocar"
        await query.message.reply_text(f"Envía la clave que quieres {verb}. Puedes cancelar con /cancel.")
        return 1

    await query.message.reply_text("Procesando…")
    try:
        if action == "generate":
            result = await asyncio.to_thread(store().generate, 30)
            text = (
                f"Clave nueva: {result['key']}\n"
                f"Válida hasta: {result['expires_at']} (UTC)\n"
                "Cópiala ahora; no se guarda en texto legible."
            )
        elif action == "list":
            items = await asyncio.to_thread(store().list_keys)
            if not items:
                text = "Aún no hay claves."
            else:
                text = "Claves recientes (solo se muestran prefijos):\n" + "\n".join(
                    f"{item['key_prefix']}… | {item['status']} | vence {item['expires_at']}"
                    for item in items[:15]
                )
                if len(items) > 15:
                    text += f"\n… y {len(items) - 15} más."
        elif action == "stats":
            stats = await asyncio.to_thread(store().stats)
            text = (
                f"Total: {stats['total']} | Activas: {stats['active']} | "
                f"Expiradas: {stats['expired']} | Revocadas: {stats['revoked']}"
            )
        elif action == "backup":
            path = await asyncio.to_thread(store().backup)
            text = f"Respaldo creado en el servidor: {path}"
        else:
            text = "Acción no válida. Usa /start para abrir el menú."
    except (OSError, ValueError) as exc:
        LOGGER.exception("Falló una operación del administrador")
        text = f"No se pudo completar la operación: {exc}"
    await query.message.reply_text(text, reply_markup=menu_markup())
    return ConversationHandler.END


@admin_only
async def receive_key(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    action = context.user_data.pop(PENDING_KEY, None)
    key = (update.effective_message.text or "").strip()
    if action not in {"verify", "revoke"} or not key:
        await update.effective_message.reply_text("Operación cancelada. Usa /start para volver al menú.")
        return ConversationHandler.END
    try:
        if action == "verify":
            result = await asyncio.to_thread(store().verify, key)
            labels = {
                "active": f"Clave válida hasta {result['expires_at']} (UTC).",
                "expired": f"Clave expirada el {result['expires_at']} (UTC).",
                "revoked": "La clave fue revocada.",
                "invalid": "Clave no encontrada.",
            }
            text = labels[result["status"]]
        else:
            result = await asyncio.to_thread(store().revoke, key)
            text = {
                "revoked": "Clave revocada.",
                "already_revoked": "La clave ya estaba revocada.",
                "not_found": "Clave no encontrada.",
            }[result]
    except (OSError, ValueError) as exc:
        LOGGER.exception("Falló una operación del administrador")
        text = f"No se pudo completar la operación: {exc}"
    await update.effective_message.reply_text(text, reply_markup=menu_markup())
    return ConversationHandler.END


@admin_only
async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data.clear()
    await update.effective_message.reply_text("Operación cancelada. Usa /start para volver al menú.")
    return ConversationHandler.END


def main() -> None:
    token = os.getenv("TELEGRAM_TOKEN", "").strip()
    if not token:
        raise SystemExit("Configura TELEGRAM_TOKEN en .env antes de iniciar el bot.")
    admin_id()  # Valida configuración antes de arrancar.
    global STORE
    STORE = KeyStore()
    application = Application.builder().token(token).build()
    conversation = ConversationHandler(
        entry_points=[CallbackQueryHandler(button_handler)],
        states={1: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_key)]},
        fallbacks=[CommandHandler("cancel", cancel)],
        allow_reentry=True,
    )
    application.add_handler(CommandHandler("start", start))
    application.add_handler(conversation)
    application.add_handler(CommandHandler("cancel", cancel))
    LOGGER.info("Bot de Manager iniciado; el ID administrador no se imprime.")
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
