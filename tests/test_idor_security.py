"""Tests for IDOR/BOLA authorization checks."""
from __future__ import annotations

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps_authz import (
    _get_user_company_ids,
    admin_v2_access_allowed,
    permissions_for_user,
    require_company_access,
    require_company_access_optional,
    require_permission,
    require_resource_access,
    user_has_permission,
)
from app.models.company import Company
from app.models.user import User


class _FakeUser:
    def __init__(self, id: int, company_id: int | None, is_super_admin: bool = False, is_active: bool = True, role: str = "admin"):
        self.id = id
        self.company_id = company_id
        self.is_super_admin = is_super_admin
        self.is_active = is_active
        self.role = role


class _FakeDb:
    def __init__(self, company_map=None):
        self.company_map = company_map or {}

    async def get(self, model, pk):
        return self.company_map.get(pk)


@pytest.mark.asyncio
async def test_super_admin_has_access_to_all_companies():
    user = _FakeUser(id=1, company_id=None, is_super_admin=True)
    result = await _get_user_company_ids(None, user)
    assert result is None


def test_role_permissions_are_fail_closed_and_super_admin_is_unrestricted():
    viewer = _FakeUser(id=7, company_id=5, role="user")
    editor = _FakeUser(id=8, company_id=5, role="editor")
    unknown = _FakeUser(id=9, company_id=5, role="unknown")
    super_admin = _FakeUser(id=1, company_id=None, is_super_admin=True)

    assert user_has_permission(viewer, "content.read")
    assert not user_has_permission(viewer, "content.manage")
    assert user_has_permission(editor, "content.manage")
    assert permissions_for_user(unknown) == frozenset()
    assert user_has_permission(super_admin, "anything.at.all")


def test_require_permission_rejects_viewer_mutation():
    guard = require_permission("content.manage")
    viewer = _FakeUser(id=7, company_id=5, role="user")
    editor = _FakeUser(id=8, company_id=5, role="editor")

    with pytest.raises(HTTPException) as exc_info:
        guard(current_user=viewer)
    assert exc_info.value.status_code == 403
    assert guard(current_user=editor) is editor


def test_admin_v2_canary_flag_scopes_regular_tenants():
    tenant_5 = _FakeUser(id=5, company_id=5)
    tenant_8 = _FakeUser(id=8, company_id=8)
    unknown_role = _FakeUser(id=9, company_id=5, role="unknown")
    super_admin = _FakeUser(id=1, company_id=None, is_super_admin=True)

    assert not admin_v2_access_allowed(tenant_5, enabled=False, company_ids=set())
    assert admin_v2_access_allowed(tenant_5, enabled=True, company_ids=set())
    assert admin_v2_access_allowed(tenant_5, enabled=True, company_ids={5})
    assert not admin_v2_access_allowed(tenant_8, enabled=True, company_ids={5})
    assert not admin_v2_access_allowed(unknown_role, enabled=True, company_ids=set())
    assert admin_v2_access_allowed(super_admin, enabled=True, company_ids={5})


@pytest.mark.asyncio
async def test_user_without_company_has_no_access():
    # A non-super-admin without a company assignment must NOT have global access.
    user = _FakeUser(id=2, company_id=None, is_super_admin=False)
    result = await _get_user_company_ids(None, user)
    assert result == set()


@pytest.mark.asyncio
async def test_regular_user_has_access_only_to_own_company():
    user = _FakeUser(id=3, company_id=5, is_super_admin=False)
    result = await _get_user_company_ids(None, user)
    assert result == {5}


@pytest.mark.asyncio
async def test_require_company_access_super_admin():
    user = _FakeUser(id=1, company_id=None, is_super_admin=True)
    company = Company(id=10, name="Test")
    db = _FakeDb(company_map={10: company})

    result = await require_company_access(10, db, user)
    assert result.id == 10


@pytest.mark.asyncio
async def test_require_company_access_regular_user_own_company():
    user = _FakeUser(id=3, company_id=5, is_super_admin=False)
    company = Company(id=5, name="Test")
    db = _FakeDb(company_map={5: company})

    result = await require_company_access(5, db, user)
    assert result.id == 5


@pytest.mark.asyncio
async def test_require_company_access_regular_user_other_company():
    user = _FakeUser(id=3, company_id=5, is_super_admin=False)
    company = Company(id=10, name="Test")
    db = _FakeDb(company_map={10: company})

    with pytest.raises(HTTPException) as exc_info:
        await require_company_access(10, db, user)
    assert exc_info.value.status_code == 403


@pytest.mark.asyncio
async def test_require_company_access_denies_user_without_company():
    # Regression: company_id=None must NOT be treated as super admin.
    user = _FakeUser(id=4, company_id=None, is_super_admin=False)
    company = Company(id=10, name="Test")
    db = _FakeDb(company_map={10: company})

    with pytest.raises(HTTPException) as exc_info:
        await require_company_access(10, db, user)
    assert exc_info.value.status_code == 403


@pytest.mark.asyncio
async def test_require_resource_access_denies_user_without_company():
    user = _FakeUser(id=4, company_id=None, is_super_admin=False)
    with pytest.raises(HTTPException) as exc_info:
        await require_resource_access(10, db=None, current_user=user)
    assert exc_info.value.status_code == 403


@pytest.mark.parametrize(
    "path",
    [
        "/companies/{company_id}/projects/{project_id}/ar-content/{content_id}/photo",
        "/companies/{company_id}/projects/{project_id}/ar-content/{content_id}/video",
    ],
)
def test_ar_content_media_replacement_requires_company_access(path):
    """Media replacement must not be callable across tenant boundaries."""
    from app.api.routes.ar_content import router

    route = next(route for route in router.routes if getattr(route, "path", None) == path)
    dependency_calls = {dependency.call for dependency in route.dependant.dependencies}

    assert require_company_access in dependency_calls


@pytest.mark.parametrize(
    ("module_name", "path", "guard_name"),
    [
        ("projects", "/projects", "require_project_manage"),
        ("projects", "/projects/{project_id}", "require_project_manage"),
        ("ar_content", "/companies/{company_id}/projects/{project_id}/ar-content/{content_id}/photo", "require_content_manage"),
        ("ar_content", "/ar-content/{content_id}", "require_content_manage"),
        ("videos", "/ar-content/{content_id}/videos/{video_id}/set-active", "require_video_manage"),
        ("videos", "/ar-content/{content_id}/videos/{video_id}/schedules", "require_schedule_manage"),
        ("rotation", "/ar-content/{content_id}", "require_schedule_manage"),
        ("companies", "/companies/{company_id}", "require_organization_manage"),
        ("storage", "/companies/{company_id}/storage", "require_organization_manage"),
    ],
)
def test_mutating_routes_enforce_role_permission(module_name, path, guard_name):
    from importlib import import_module

    router = import_module(f"app.api.routes.{module_name}").router
    matching_routes = [route for route in router.routes if getattr(route, "path", None) == path]
    dependency_names = {
        getattr(dependency.call, "__name__", "")
        for route in matching_routes
        for dependency in route.dependant.dependencies
    }

    assert guard_name in dependency_names


@pytest.mark.asyncio
async def test_require_super_admin_dependency():
    from app.api.deps_authz import require_super_admin

    regular = _FakeUser(id=5, company_id=1, is_super_admin=False)
    with pytest.raises(HTTPException) as exc_info:
        require_super_admin(current_user=regular)
    assert exc_info.value.status_code == 403

    admin = _FakeUser(id=6, company_id=None, is_super_admin=True)
    assert require_super_admin(current_user=admin).id == 6


@pytest.mark.asyncio
async def test_require_company_access_company_not_found():
    user = _FakeUser(id=3, company_id=5, is_super_admin=False)
    db = _FakeDb(company_map={})

    with pytest.raises(HTTPException) as exc_info:
        await require_company_access(99, db, user)
    assert exc_info.value.status_code == 404


@pytest.mark.asyncio
async def test_require_resource_access_regular_user_own_resource():
    user = _FakeUser(id=3, company_id=5, is_super_admin=False)
    result = await require_resource_access(5, db=None, current_user=user)
    assert result.id == 3


@pytest.mark.asyncio
async def test_require_resource_access_regular_user_other_resource():
    user = _FakeUser(id=3, company_id=5, is_super_admin=False)
    with pytest.raises(HTTPException) as exc_info:
        await require_resource_access(10, db=None, current_user=user)
    assert exc_info.value.status_code == 403


@pytest.mark.asyncio
async def test_require_company_access_optional_returns_none_for_no_user():
    result = await require_company_access_optional(10, db=None, current_user=None)
    assert result == (None, None)


@pytest.mark.asyncio
async def test_require_company_access_optional_company_not_found():
    user = _FakeUser(id=3, company_id=5, is_super_admin=False)
    db = _FakeDb(company_map={})
    result = await require_company_access_optional(99, db, user)
    assert result[0] is None
    assert result[1].id == 3


@pytest.mark.asyncio
async def test_require_company_access_optional_denies_other_company():
    user = _FakeUser(id=3, company_id=5, is_super_admin=False)
    company = Company(id=10, name="Test")
    db = _FakeDb(company_map={10: company})
    with pytest.raises(HTTPException) as exc_info:
        await require_company_access_optional(10, db, user)
    assert exc_info.value.status_code == 403
