"""Resolve identity using Firebase, never client-supplied profile fields."""

import httpx


async def verify_firebase_token(token: str, api_key: str) -> dict:
    async with httpx.AsyncClient(timeout=10) as client:
        response = await client.post(
            "https://identitytoolkit.googleapis.com/v1/accounts:lookup",
            params={"key": api_key}, json={"idToken": token},
        )
        if response.status_code == 400:
            raise ValueError("Invalid Google authentication token")
        response.raise_for_status()
        users = response.json().get("users", [])
    if not users or not users[0].get("localId") or users[0].get("disabled"):
        raise ValueError("Invalid Google authentication token")
    account = users[0]
    email = account.get("email") or ""
    return {"id": "firebase_" + account["localId"], "email": email,
            "username": email.split("@")[0] or account["localId"],
            "fullName": account.get("displayName") or "Google User",
            "photoURL": account.get("photoUrl") or ""}
