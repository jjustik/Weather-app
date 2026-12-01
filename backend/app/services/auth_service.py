from sqlalchemy.ext.asyncio import AsyncSession
from typing import Annotated
from app.db import get_async_session
from fastapi import BackgroundTasks, Depends
import uuid
import secrets
from redis.asyncio import Redis

from app.logger import logger
from app.exceptions import (
    UserAlreadyExistsException, 
    InvalidRefreshTokenException,
    RefreshTokenNotProvidedException,
    UserNotFoundException,
    PasswordResetTokenInvalidException)

from app.config import settings
from app.utils.auth import (
    hash_password, 
    verify_password, 
    dummy_hash, 
    create_access_token, 
    create_refresh_token,
    token_hash,
    verify_token)
from app.utils.email import send_reset_email
from app.models.user import User
from app.services.user_service import UserService


class AuthService:
    def __init__(self, db_session: AsyncSession):
        self.db_session = db_session
        self.user_service = UserService(db_session)


    async def authenticate_user(self, email: str, password: str) -> User | None:
        user = await self.user_service.get_by_email(email)

        if not user:
            verify_password(password, dummy_hash)
            return None
        if not verify_password(password, user.password_hash):
            return None
        return user


    async def register_user(self, email: str, password: str) -> User:
        email_value = email.strip().lower()

        password_hash = hash_password(password=password)

        if await self.user_service.email_exists(email_value):
            raise UserAlreadyExistsException(email_value)

        user = await self.user_service.create_user(email=email_value, password_hash=password_hash)

        return user


    async def get_auth_tokens(self, user: User) -> tuple[str, str]:
        access_token = create_access_token(
            data={"sub": str(user.id)}
        )

        refresh_token = create_refresh_token(
            data={"sub": str(user.id)}
        )

        user.refresh_token_hash = token_hash(refresh_token)

        await self.db_session.commit()

        return access_token, refresh_token


    async def refresh_tokens(self, refresh_token: str) -> tuple[str, str]:
        if not refresh_token:
            logger.warning("Refresh token is missing")
            raise RefreshTokenNotProvidedException()

        payload = verify_token(token=refresh_token, secret_key=settings.refresh_secret_key)

        if not payload or payload.get("type") != "refresh":
            logger.warning("Invalid refresh token provided")
            raise InvalidRefreshTokenException()

        user_id_str = payload.get("sub")
        if not isinstance(user_id_str, str):
            raise InvalidRefreshTokenException()

        try:
            user_id = uuid.UUID(user_id_str)
        except ValueError:
            raise InvalidRefreshTokenException()
        user = await self.user_service.get_by_id(user_id)

        if not user or user.refresh_token_hash != token_hash(refresh_token):
            logger.warning(f"Invalid refresh token for UID {user_id_str}")
            raise InvalidRefreshTokenException(user_id=user_id_str)

        new_access_token, new_refresh_token = await self.get_auth_tokens(user=user)

        return new_access_token, new_refresh_token


    async def logout_user(self, user: User) -> None:
        user.refresh_token_hash = None
        await self.db_session.commit()


    async def update_password(self, user: User, new_password: str) -> None:
        user.password_hash = hash_password(new_password)
        user.refresh_token_hash = None
        await self.db_session.commit()


    async def request_password_reset(
        self,
        email: str,
        redis_client: Redis,
        background_tasks: BackgroundTasks,
    ) -> None:
        email_value = email.strip().lower()
        user = await self.user_service.get_by_email(email_value)

        if user is None:
            return

        reset_token = secrets.token_urlsafe(32)
        await redis_client.setex(f"reset:{reset_token}", 900, str(user.id))

        frontend_url = "https://justik-weather.vercel.app/reset-password.html"
        reset_link = f"{frontend_url}?token={reset_token}"

        background_tasks.add_task(send_reset_email, user.email, reset_link)


    async def reset_password(
            self, 
            reset_token: str,
            new_password: str,
            redis_client: Redis,
            ) -> None:
        token_key = f"reset:{reset_token}"
        user_id_str = await redis_client.get(token_key)

        if user_id_str is None:
            logger.warning("Invalid password reset token")
            raise PasswordResetTokenInvalidException()

        try:
            user_id = uuid.UUID(user_id_str)
        except ValueError:
            raise PasswordResetTokenInvalidException()
        user = await self.user_service.get_by_id(user_id)

        if user is None:
            raise UserNotFoundException(user_id_str)

        await self.update_password(user, new_password)

        await redis_client.delete(token_key)
        

def get_auth_service(db_session: Annotated[AsyncSession, Depends(get_async_session)]) -> AuthService:
    return AuthService(db_session)