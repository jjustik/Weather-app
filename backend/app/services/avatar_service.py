from urllib.parse import urlparse
from uuid import uuid4

from fastapi import Depends
from typing import Annotated
from app.models.user import User
from app.services.user_service import UserService, get_user_service
from app.exceptions import (
    AvatarUploadFailedException,
    ImageTooLargeException,
    InvalidImageExtensionException,
)
from app.logger import logger
from app.utils.avatars import delete_file_from_r2, upload_file_to_r2


class AvatarService:
    def __init__(self, user_service: UserService):
        self.user_service = user_service

    def validate_avatar(self, content_type: str, size: int) -> str:
        allowed_types = {
            "image/jpeg": ".jpg",
            "image/png": ".png",
            "image/webp": ".webp",
        }

        extension = allowed_types.get(content_type)
        if extension is None:
            raise InvalidImageExtensionException()

        max_size = 10 * 1024 * 1024
        if size > max_size:
            raise ImageTooLargeException()

        return extension

    async def upload_avatar(
        self,
        user: User,
        file_bytes: bytes,
        content_type: str,
    ) -> str:
        extension = self.validate_avatar(content_type, len(file_bytes))
        filename = f"avatars/{user.id}_{uuid4().hex}{extension}"

        avatar_url = await upload_file_to_r2(
            file_bytes=file_bytes,
            filename=filename,
            content_type=content_type,
        )

        await self.user_service.update_avatar(user, avatar_url)
        return avatar_url

    async def delete_avatar(self, user: User) -> None:
        if user.avatar_url:
            object_key = urlparse(user.avatar_url).path.lstrip("/")

            try:
                await delete_file_from_r2(object_key)
            except Exception as error:
                logger.error(
                    f"Failed to delete avatar from R2 for user {user.id}: {error}"
                )
                raise AvatarUploadFailedException(reason=str(error)) from error

        await self.user_service.remove_avatar(user)


def get_avatar_service(
    user_service: Annotated[UserService, Depends(get_user_service)],
) -> AvatarService:
    return AvatarService(user_service)