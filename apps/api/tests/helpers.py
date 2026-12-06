"""본 개발 테스트 공용 도우미."""

import itertools

from httpx import AsyncClient

_n = itertools.count(1)


async def signup(client: AsyncClient, nickname: str | None = None) -> dict:
    i = next(_n)
    r = await client.post(
        "/api/auth/signup",
        json={"email": f"user{i}@test.local", "password": "password123", "nickname": nickname or f"u{i}"},
    )
    assert r.status_code == 201, r.text
    d = r.json()["data"]
    d["headers"] = {"Authorization": f"Bearer {d['tokens']['access_token']}"}
    d["email"] = f"user{i}@test.local"
    return d


async def gid(client: AsyncClient, code: str) -> int:
    groups = (await client.get("/api/groups")).json()["data"]
    return next(g["id"] for g in groups if g["code"] == code)


async def set_groups(
    client: AsyncClient, headers: dict, my=("gen20", ["org_new"]), target=("gen50", ["org_dev"], None)
) -> None:
    body = {"my": {"gen": my[0], "orgs": my[1]}, "target": {"gen": target[0], "orgs": target[1], "lang": target[2]}}
    r = await client.put("/api/me/groups", json=body, headers=headers)
    assert r.status_code == 200, r.text


def walk(obj):
    """응답 JSON의 모든 (키, 값)을 재귀로 (LOS-4 검사용)."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k, v
            yield from walk(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from walk(v)
