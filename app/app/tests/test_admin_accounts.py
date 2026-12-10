"""Окно администрирования: только admin, логин в файлы входа, сброс без выдачи пароля, смена ролей гасит сессию."""
from __future__ import annotations

from pathlib import Path

GOOD = "correct-horse-battery"


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _allow_path() -> Path:
    from app.app.config import get_settings

    return Path(get_settings().login_allowlist_path)


def _roles_path() -> Path:
    from app.app.config import get_settings

    return Path(get_settings().login_roles_path)


def test_menu_is_in_the_shell_and_script_hides_it_from_others(client, manager_token):
    html = client.get("/", headers=_auth(manager_token)).text
    assert 'id="nav-accounts"' in html and "Администрирование" in html
    assert 'id="accountsModal"' in html and "пароль не создаётся" in html
    assert "/static/admin_accounts.js" in html
    script = (Path(__file__).resolve().parents[1] / "static" / "admin_accounts.js").read_text(encoding="utf-8")
    assert "primary_analitics_role') !== 'admin'" in script


def test_anonymous_and_non_admin_cannot_touch_accounts(client, manager_token, user_token):
    allow_before = _allow_path().read_text(encoding="utf-8")
    roles_before = _roles_path().read_text(encoding="utf-8")
    client.cookies.clear()
    assert client.get("/admin/accounts").status_code == 401
    for token in (manager_token, user_token):
        headers = _auth(token)
        assert client.get("/admin/accounts", headers=headers).status_code == 403
        assert client.post("/admin/accounts", json={"login": "sneak.portal@example.com"}, headers=headers).status_code == 403
        assert client.put(
            "/admin/accounts/roles",
            json={"login": "Manager", "roles": ["admin"]},
            headers=headers,
        ).status_code == 403
        assert client.post("/admin/accounts/reset", json={"login": "Admin"}, headers=headers).status_code == 403
    assert _allow_path().read_text(encoding="utf-8") == allow_before
    assert _roles_path().read_text(encoding="utf-8") == roles_before
    assert "sneak.portal@example.com" not in allow_before


def test_add_defaults_to_manager_and_keeps_comments(client, admin_token):
    allow = _allow_path()
    allow.write_text("# шапка списка\n" + allow.read_text(encoding="utf-8"), encoding="utf-8")
    response = client.post("/admin/accounts", json={"login": "  newbie.portal@example.com  "}, headers=_auth(admin_token))
    assert response.status_code == 201
    body = response.json()
    assert body["login"] == "newbie.portal@example.com"
    assert body["roles"] == ["manager"]
    assert "password" not in body
    text = allow.read_text(encoding="utf-8")
    assert text.startswith("# шапка списка\n")
    assert "newbie.portal@example.com" in text
    assert "Admin" in text
    roles = _roles_path().read_text(encoding="utf-8")
    assert "newbie.portal@example.com | manager" in roles
    assert "Admin | admin" in roles
    listed = client.get("/admin/accounts", headers=_auth(admin_token)).json()
    assert "password_hash" not in str(listed) and "argon" not in str(listed).lower()
    row = next(item for item in listed["items"] if item["login"] == "newbie.portal@example.com")
    assert row["roles"] == ["manager"] and row["has_password"] is False and row["reset_pending"] is False
    again = client.post("/admin/accounts", json={"login": "Newbie.Portal@example.com"}, headers=_auth(admin_token))
    assert again.status_code == 409


def test_rejects_injection_and_mixed_roles(client, admin_token):
    headers = _auth(admin_token)
    before = _allow_path().read_text(encoding="utf-8")
    for login in ("bad\nkeeper.portal@example.com | admin", "bad | admin", "bad#hidden"):
        response = client.post("/admin/accounts", json={"login": login}, headers=headers)
        assert response.status_code == 400, login
    mixed = client.post(
        "/admin/accounts",
        json={"login": "mixed.portal@example.com", "roles": ["user", "admin"]},
        headers=headers,
    )
    assert mixed.status_code == 400
    assert "совмещать" in mixed.json()["detail"]
    assert _allow_path().read_text(encoding="utf-8") == before
    assert "mixed.portal@example.com" not in before
    assert "keeper.portal@example.com" not in _roles_path().read_text(encoding="utf-8")


def test_role_change_closes_session_and_keeps_password(client, admin_token):
    from app.app.services import personal_password

    headers = _auth(admin_token)
    assert client.post(
        "/admin/accounts",
        json={"login": "keeper.portal@example.com", "roles": ["manager", "admin"]},
        headers=headers,
    ).status_code == 201
    assert "keeper.portal@example.com | admin,manager" in _roles_path().read_text(encoding="utf-8")
    personal_password.set_initial("keeper.portal@example.com", GOOD, GOOD)
    version = personal_password.current_version("keeper.portal@example.com")
    same = client.put(
        "/admin/accounts/roles",
        json={"login": "keeper.portal@example.com", "roles": ["manager", "admin"]},
        headers=headers,
    )
    assert same.status_code == 200
    assert same.json()["sessions_closed"] is False
    assert personal_password.current_version("keeper.portal@example.com") == version
    changed = client.put(
        "/admin/accounts/roles",
        json={"login": "keeper.portal@example.com", "roles": ["manager"]},
        headers=headers,
    )
    assert changed.status_code == 200
    body = changed.json()
    assert body["sessions_closed"] is True and body["self"] is False and body["roles"] == ["manager"]
    assert personal_password.verify("keeper.portal@example.com", GOOD)
    assert personal_password.current_version("keeper.portal@example.com") == version + 1
    assert not personal_password.info("keeper.portal@example.com").reset_pending


def test_cannot_remove_the_last_admin_or_demote_self_without_a_replacement(client, monkeypatch):
    from app.app.config import get_settings
    from app.app.services import user_profile
    from app.app.tests.auth_helpers import access_token

    # В обычных тестах личный пароль выключен, и сессия не смотрит на версию.
    # Здесь он включён, как на портале: смена своих ролей должна закрыть вход.
    monkeypatch.setenv("PERSONAL_PASSWORD", "required")
    get_settings.cache_clear()
    monkeypatch.setattr(user_profile, "is_complete", lambda _profile: True)
    headers = _auth(access_token(client, name="Admin", telegram_id="tg-last-admin", role="admin"))
    roles = _roles_path()
    # В стенде тестов два администратора; для этой проверки оставляем одного.
    roles.write_text(roles.read_text(encoding="utf-8").replace("Bootstrap admin | admin", "Bootstrap admin | manager"), encoding="utf-8")
    denied = client.put("/admin/accounts/roles", json={"login": "Admin", "roles": ["manager"]}, headers=headers)
    assert denied.status_code == 400
    assert "администратор" in denied.json()["detail"]
    assert "Admin | admin" in _roles_path().read_text(encoding="utf-8")
    assert client.get("/admin/accounts", headers=headers).status_code == 200
    assert client.post(
        "/admin/accounts",
        json={"login": "keeper.portal@example.com", "roles": ["admin"]},
        headers=headers,
    ).status_code == 201
    demoted = client.put("/admin/accounts/roles", json={"login": "Admin", "roles": ["manager"]}, headers=headers)
    assert demoted.status_code == 200
    assert demoted.json()["self"] is True and demoted.json()["sessions_closed"] is True
    assert client.get("/admin/accounts", headers=headers).status_code == 401
    assert "keeper.portal@example.com | admin" in _roles_path().read_text(encoding="utf-8")


def test_reset_clears_hash_and_does_not_return_it(client, admin_token):
    from app.app.db import SessionLocal
    from app.app.models.user_activity_log import UserActivityLog
    from app.app.services import personal_password

    headers = _auth(admin_token)
    assert client.post("/admin/accounts", json={"login": "keeper.portal@example.com"}, headers=headers).status_code == 201
    missing = client.post("/admin/accounts/reset", json={"login": "keeper.portal@example.com"}, headers=headers)
    assert missing.status_code == 400
    assert not personal_password.has_password("keeper.portal@example.com")
    personal_password.set_initial("keeper.portal@example.com", GOOD, GOOD)
    response = client.post("/admin/accounts/reset", json={"login": "keeper.portal@example.com"}, headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert body == {"ok": True, "login": "keeper.portal@example.com", "self": False}
    assert "argon" not in response.text.lower()
    assert not personal_password.verify("keeper.portal@example.com", GOOD)
    info = personal_password.info("keeper.portal@example.com")
    assert info.reset_pending and not info.has_password and info.version >= 2
    db = SessionLocal()
    try:
        rows = db.query(UserActivityLog).filter(UserActivityLog.action.in_(("account_add", "password_reset"))).all()
    finally:
        db.close()
    assert {row.action for row in rows} >= {"account_add", "password_reset"}
    blob = " ".join((row.meta_json or "") + (row.content or "") for row in rows)
    assert "keeper.portal@example.com" in blob
    assert GOOD not in blob and "argon" not in blob.lower()


def test_unknown_role_is_rejected(client, admin_token):
    response = client.post(
        "/admin/accounts",
        json={"login": "newbie.portal@example.com", "roles": ["owner"]},
        headers=_auth(admin_token),
    )
    assert response.status_code == 400
    assert "newbie.portal@example.com" not in _allow_path().read_text(encoding="utf-8")
