"""Учётки входа для администратора: список, добавление, роли, сброс пароля.

Источник истины — файлы ``Login_up.txt`` и ``Login_roles.txt`` (как при правке руками).
Пароль здесь не задаётся: новый человек получает код и придумывает его сам.
Сброс — тот же ``personal_password.reset``. Смена ролей гасит сессии (``bump_version``), хеш не стирает.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from filelock import FileLock, Timeout
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.app.config import Settings, get_settings
from app.app.models.user import User
from app.app.models.user_profile import UserProfile
from app.app.services import personal_password
from app.app.services.login_allowlist import load_allowlist, login_key
from app.app.services.login_roles import (
    CUSTOMER_ROLE,
    DEFAULT_ROLE,
    KNOWN_ROLES,
    STAFF_ROLES,
    load_roles_map,
    role_label,
    roles_for,
)
from app.app.services.user_activity import (
    ACTION_ACCOUNT_ADD,
    ACTION_PASSWORD_RESET,
    ACTION_ROLES_SET,
    BLOCK_AUTH,
    log_activity,
)

logger = logging.getLogger("primaryanalitics.admin_accounts")

_ROLE_ORDER = ("admin", "manager", "user")
_LOCK_WAIT_SEC = 10


class AccountError(ValueError):
    """Правка списка входа не прошла; текст можно показывать администратору."""


class AccountExists(AccountError):
    """Логин уже есть в списке входа."""


def role_options() -> list[dict[str, str]]:
    return [{"role": role, "label": role_label(role)} for role in _ROLE_ORDER]


def clean_login(value: str) -> str:
    """Логин одной строкой. Перенос, «|» и «#» в файл входа не пишем — ими можно дописать чужую строку."""
    text = (value or "").strip()
    if not text or len(text) > 200:
        raise AccountError("Укажите логин")
    if any(ord(ch) < 32 or ch in "|#" for ch in text):
        raise AccountError("В логине нельзя использовать перенос строки, «|» и «#»")
    if login_key(text) == "":
        raise AccountError("Укажите логин")
    return text


def normalize_roles(roles: list[str] | None, *, default_manager: bool) -> list[str]:
    """Порядок ролей фиксированный. Пустой список при добавлении — только менеджер."""
    picked: list[str] = []
    for raw in roles or []:
        role = str(raw).strip().casefold()
        if not role:
            continue
        if role not in KNOWN_ROLES:
            raise AccountError("Неизвестная роль")
        if role not in picked:
            picked.append(role)
    if not picked:
        if default_manager:
            return [DEFAULT_ROLE]
        raise AccountError("Выберите хотя бы одну роль")
    if CUSTOMER_ROLE in picked and (set(picked) & STAFF_ROLES):
        raise AccountError("Заказчика нельзя совмещать с администратором или менеджером")
    return [role for role in _ROLE_ORDER if role in picked]


def _card_names(db: Session) -> dict[str, tuple[str, str]]:
    """Логин (без регистра) → имя и фамилия из личной карточки. Без карточки пары нет."""
    rows = db.execute(
        select(User.name, UserProfile.first_name, UserProfile.last_name).outerjoin(
            UserProfile, UserProfile.user_id == User.id
        )
    ).all()
    found: dict[str, tuple[str, str]] = {}
    for name, first, last in rows:
        key = login_key(name or "")
        if not key:
            continue
        pair = ((first or "").strip(), (last or "").strip())
        previous = found.get(key)
        if previous is None or (not any(previous) and any(pair)):
            found[key] = pair
    return found


def list_accounts(db: Session, settings: Settings | None = None) -> dict:
    """Логины из списка входа, их роли, имя из карточки и есть ли личный пароль. Хешей в ответе нет."""
    settings = settings or get_settings()
    allow = load_allowlist(settings.login_allowlist_path)
    mapped = load_roles_map(settings.login_roles_path)
    passwords = personal_password.all_info()
    names = _card_names(db)
    items = []
    for key, display in allow.items():
        roles = list(mapped.get(key) or [DEFAULT_ROLE])
        info = passwords.get(key)
        first_name, last_name = names.get(key, ("", ""))
        items.append(
            {
                "login": display,
                "first_name": first_name,
                "last_name": last_name,
                "roles": roles,
                "role_labels": [role_label(role) for role in roles],
                "has_password": bool(info and info.has_password),
                "reset_pending": bool(info and info.reset_pending),
            }
        )
    items.sort(key=lambda row: login_key(row["login"]))
    return {"items": items, "role_options": role_options()}


def add_account(db: Session, actor: User, login: str, roles: list[str] | None) -> dict:
    display = clean_login(login)
    chosen = normalize_roles(roles, default_manager=True)
    settings = get_settings()
    key = login_key(display)
    with _lock(settings):
        allow = load_allowlist(settings.login_allowlist_path)
        if key in allow:
            raise AccountExists(f"Логин «{allow[key]}» уже есть в списке. Новая строка не добавлена.")
        _append_allow(settings.login_allowlist_path, display)
        try:
            _write_roles(settings.login_roles_path, key, display, chosen)
        except Exception:
            _remove_allow(settings.login_allowlist_path, key)
            raise
    logger.info("admin_accounts.add actor=%s login=%s roles=%s", actor.id, key, ",".join(chosen))
    log_activity(
        db,
        user_id=actor.id,
        block=BLOCK_AUTH,
        action=ACTION_ACCOUNT_ADD,
        title="Добавлен логин",
        content=display,
        target_kind="login",
        target_id=key,
        meta={"login": display, "roles": chosen},
    )
    return {"login": display, "roles": chosen, "role_labels": [role_label(role) for role in chosen]}


def set_roles(db: Session, actor: User, login: str, roles: list[str] | None) -> dict:
    """Записать роли логина. Набор изменился — сессии этого логина гаснут, пароль остаётся."""
    settings = get_settings()
    key = login_key(clean_login(login))
    chosen = normalize_roles(roles, default_manager=False)
    with _lock(settings):
        allow = load_allowlist(settings.login_allowlist_path)
        if key not in allow:
            raise AccountError("Такого логина в списке входа нет")
        display = allow[key]
        current = roles_for(display, settings.login_roles_path)
        if set(current) == set(chosen):
            changed = False
            stored = list(current)
        else:
            if not _admins_after(settings, key, chosen):
                raise AccountError("Должен остаться хотя бы один администратор")
            _write_roles(settings.login_roles_path, key, display, chosen)
            changed = True
            stored = chosen
    sessions_closed = personal_password.bump_version(display) > 0 if changed else False
    if changed:
        logger.info("admin_accounts.roles actor=%s login=%s roles=%s", actor.id, key, ",".join(chosen))
        log_activity(
            db,
            user_id=actor.id,
            block=BLOCK_AUTH,
            action=ACTION_ROLES_SET,
            title="Изменены роли",
            content=display,
            target_kind="login",
            target_id=key,
            meta={"login": display, "roles": chosen},
        )
    return {
        "login": display,
        "roles": stored,
        "role_labels": [role_label(role) for role in stored],
        "sessions_closed": sessions_closed,
        "self": login_key(actor.name) == key,
    }


def reset_password(db: Session, actor: User, login: str) -> dict:
    """Сбросить личный пароль. Новый пароль администратор не задаёт и не получает."""
    settings = get_settings()
    key = login_key(clean_login(login))
    allow = load_allowlist(settings.login_allowlist_path)
    if key not in allow:
        raise AccountError("Такого логина в списке входа нет")
    display = allow[key]
    info = personal_password.info(display)
    if not info.has_password and not info.reset_pending:
        raise AccountError("Пароль ещё не задан — человек задаст его при регистрации")
    personal_password.reset(display)
    logger.info("admin_accounts.reset actor=%s login=%s", actor.id, key)
    log_activity(
        db,
        user_id=actor.id,
        block=BLOCK_AUTH,
        action=ACTION_PASSWORD_RESET,
        title="Сброшен личный пароль",
        content=display,
        target_kind="login",
        target_id=key,
        meta={"login": display},
    )
    return {"ok": True, "login": display, "self": login_key(actor.name) == key}


def _admins_after(settings: Settings, key: str, roles: list[str]) -> set[str]:
    """Кто останется администратором в списке входа, если этому логину записать такие роли."""
    allow = load_allowlist(settings.login_allowlist_path)
    mapped = load_roles_map(settings.login_roles_path)
    mapped[key] = list(roles)
    return {login for login in allow if "admin" in mapped.get(login, [])}


@contextmanager
def _lock(settings: Settings) -> Iterator[None]:
    folder = settings.data_dir / "locks"
    folder.mkdir(parents=True, exist_ok=True)
    lock = FileLock(str(folder / "admin_accounts.lock"))
    try:
        lock.acquire(timeout=_LOCK_WAIT_SEC)
    except Timeout as exc:
        raise AccountError("Список логинов сейчас сохраняет другой администратор. Повторите через несколько секунд.") from exc
    try:
        yield
    finally:
        lock.release()


def _append_allow(path: Path, display: str) -> None:
    lines = path.read_text(encoding="utf-8-sig").splitlines() if path.is_file() else []
    lines.append(display)
    _atomic_write(path, "\n".join(lines) + "\n")


def _remove_allow(path: Path, key: str) -> None:
    lines: list[str] = []
    if path.is_file():
        for raw in path.read_text(encoding="utf-8-sig").splitlines():
            line = raw.strip()
            if line and not line.startswith("#") and login_key(line) == key:
                continue
            lines.append(raw)
    text = ("\n".join(lines).rstrip() + "\n") if lines else ""
    _atomic_write(path, text)


def _write_roles(path: Path, key: str, display: str, roles: list[str]) -> None:
    kept: list[str] = []
    replaced = False
    fresh = f"{display} | {','.join(roles)}"
    if path.is_file():
        for raw in path.read_text(encoding="utf-8-sig").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "|" not in line:
                kept.append(raw)
                continue
            left = line.split("|", 1)[0]
            if login_key(left) == key:
                if not replaced:
                    kept.append(fresh)
                    replaced = True
                continue
            kept.append(raw)
    if not replaced:
        kept.append(fresh)
    _atomic_write(path, "\n".join(kept).rstrip() + "\n")


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8", newline="\n")
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
