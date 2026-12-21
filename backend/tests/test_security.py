import uuid

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.domains.identity.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)


def test_password_hash_is_not_plaintext_and_verifies() -> None:
    password = "A-secure-test-password"
    password_hash = hash_password(password)

    assert password_hash != password
    assert verify_password(password, password_hash)
    assert not verify_password("wrong-password", password_hash)


def test_access_token_round_trip() -> None:
    user_id = uuid.uuid4()

    assert decode_access_token(create_access_token(user_id)) == user_id


def test_production_rejects_insecure_jwt_and_cookie() -> None:
    with pytest.raises(ValidationError):
        Settings(
            app_env="production",
            jwt_secret="development-only-change-me",
            refresh_cookie_secure=False,
            cors_origins="http://localhost:5173",
        )
