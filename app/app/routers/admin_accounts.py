"""Окно «Администрирование»: список входа, роли и сброс пароля. Только роль admin в сессии.

Кнопка в меню сама по себе ничего не разрешает: каждый запрос проверяет сессию.
Менеджер и заказчик получают 403. Пароль в запросе и в ответе не передаётся.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.app.db import get_db
from app.app.dependencies import get_current_user
from app.app.models.user import User
from app.app.services import admin_accounts as svc
from app.app.services.project_access import require_admin

router = APIRouter(tags=["admin-accounts"])


class AccountIn(BaseModel):
    login: str = Field(min_length=1, max_length=200)
    roles: list[str] = Field(default_factory=list)


class RolesIn(BaseModel):
    login: str = Field(min_length=1, max_length=200)
    roles: list[str] = Field(default_factory=list)


class ResetIn(BaseModel):
    login: str = Field(min_length=1, max_length=200)


def _admin(user: Annotated[User, Depends(get_current_user)]) -> User:
    require_admin(user)
    return user


def _call(action):
    try:
        return action()
    except svc.AccountExists as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except svc.AccountError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/admin/accounts")
def accounts_list(db: Annotated[Session, Depends(get_db)], _user: Annotated[User, Depends(_admin)]):
    return svc.list_accounts(db)


@router.post("/admin/accounts", status_code=status.HTTP_201_CREATED)
def accounts_add(
    body: AccountIn,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[User, Depends(_admin)],
):
    return _call(lambda: svc.add_account(db, user, body.login, body.roles))


@router.put("/admin/accounts/roles")
def accounts_roles(
    body: RolesIn,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[User, Depends(_admin)],
):
    return _call(lambda: svc.set_roles(db, user, body.login, body.roles))


@router.post("/admin/accounts/reset")
def accounts_reset(
    body: ResetIn,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[User, Depends(_admin)],
):
    return _call(lambda: svc.reset_password(db, user, body.login))
