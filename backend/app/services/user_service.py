from typing import Annotated
from uuid import UUID

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_async_session
from app.exceptions import UserAlreadyExistsException
from app.models.user import User


class UserService:
    def __init__(self, db_session: AsyncSession):
        self.db_session = db_session

    async def get_by_email(self, email: str) -> User | None:
        query = select(User).where(User.email == email)
        result = await self.db_session.execute(query)
        return result.scalar_one_or_none()

    async def get_by_id(self, user_id: UUID) -> User | None:
        query = select(User).where(User.id == user_id)
        result = await self.db_session.execute(query)
        return result.scalar_one_or_none()

    async def get_by_name(self, name: str) -> User | None:
        query = select(User).where(User.name == name).limit(1)
        result = await self.db_session.execute(query)
        return result.scalar_one_or_none()

    async def email_exists(self, email: str) -> bool:
        user = await self.get_by_email(email)
        return user is not None

    async def create_user(self, email: str, password_hash: str) -> User:
        user = User(
            email=email,
            name=None,
            password_hash=password_hash,
            avatar_url=None)

        self.db_session.add(user)
        await self.db_session.commit()
        await self.db_session.refresh(user)

        return user


    async def update_name(self, user: User, name: str | None) -> User:
        if name is not None and await self.name_exists(
            name,
            exclude_user_id=user.id,
        ):
            raise UserAlreadyExistsException(name)

        user.name = name
        await self.db_session.commit()
        await self.db_session.refresh(user)
        return user

    async def name_exists(
        self,
        name: str,
        exclude_user_id: UUID | None = None,
    ) -> bool:
        query = select(User).where(User.name == name).limit(1)

        if exclude_user_id is not None:
            query = query.where(User.id != exclude_user_id)

        result = await self.db_session.execute(query)
        return result.scalar_one_or_none() is not None

    async def update_cities(
        self,
        user: User,
        cities: list[str] | None,
    ) -> list[str] | None:
        user.cities = cities
        await self.db_session.commit()
        await self.db_session.refresh(user)
        return user.cities

    async def toggle_add_button(self, user: User) -> bool:
        user.add_button = not user.add_button
        await self.db_session.commit()
        await self.db_session.refresh(user)
        return user.add_button

    async def update_avatar(self, user: User, avatar_url: str) -> str | None:
        user.avatar_url = avatar_url
        await self.db_session.commit()
        await self.db_session.refresh(user)
        return user.avatar_url

    async def remove_avatar(self, user: User) -> None:
        user.avatar_url = None
        await self.db_session.commit()
        await self.db_session.refresh(user)

    

def get_user_service(
    db_session: Annotated[AsyncSession, Depends(get_async_session)]) -> UserService:
    return UserService(db_session)