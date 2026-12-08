import aiohttp

from fastapi import APIRouter, Depends, UploadFile, File
from loguru import logger
from pydantic import EmailStr
from typing import Annotated, Optional

from app.services.avatar_service import AvatarService, get_avatar_service
from app.services.user_service import UserService, get_user_service
from app.config import settings
from app.utils.auth import get_current_user
from app.models.user import User as UserModel
from app.schemas.city import CityUpdate

router = APIRouter(prefix="/users", tags=["Users"])


@router.get("/me")
async def read_me(current_user: Annotated[UserModel, Depends(get_current_user)]):
    return {
        "id": current_user.id,
        "name": current_user.name,
        "email": current_user.email,
        "avatar_url": current_user.avatar_url or None,
        "cities": current_user.cities or [],
        "add_button": current_user.add_button
    }


@router.post("/me/avatar")
async def upload_avatar(
    avatar: Annotated[UploadFile, File()],
    current_user: Annotated[UserModel, Depends(get_current_user)],
    avatar_service: Annotated[AvatarService, Depends(get_avatar_service)]
):
    
    contents = await avatar.read()

    avatar_url = await avatar_service.upload_avatar(current_user, contents, avatar.content_type)

    return {"avatar_url": avatar_url}


@router.post("/me/city")
async def update_city(
    data: CityUpdate,
    current_user: Annotated[UserModel, Depends(get_current_user)],
    user_service: Annotated[UserService, Depends(get_user_service)]
):
    cities = await user_service.update_cities(current_user, data.cities)

    return {
        "cities": cities
    }


@router.put("/me/add_button")
async def update_add_button(
    current_user: Annotated[UserModel, Depends(get_current_user)],
    user_service: Annotated[UserService, Depends(get_user_service)]
):
    value = await user_service.toggle_add_button(current_user)

    return {"add_button": value}


@router.put("/me/name")
async def update_user_name(
    current_user: Annotated[UserModel, Depends(get_current_user)],
    user_service: Annotated[UserService, Depends(get_user_service)],
    name: Optional[str] = None
):
    user = await user_service.update_name(current_user, name)

    return {"name": user.name}


@router.delete("/me/avatar")
async def delete_avatar(
    current_user: Annotated[UserModel, Depends(get_current_user)],
    avatar_service: Annotated[AvatarService, Depends(get_avatar_service)]
):
    await avatar_service.delete_avatar(current_user)

    return {"avatar_url": current_user.avatar_url}


@router.get("/validate-real-email")
async def validate_real_email(email: EmailStr) -> dict:
    url = "https://emailreputation.abstractapi.com/v1/"
    params = {
        "api_key": settings.validation_api_key,
        "email": email
    }

    timeout = aiohttp.ClientTimeout(total=3.0)

    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(url, params=params) as response:
                if response.status != 200:
                    logger.error(f"Abstract API returned status {response.status}")
                    return {"email": email, "is_exist": None, "reason": "API error or limit reached"}
                
                data = await response.json()
                deliverability_data = data.get("email_deliverability", {})
                status = deliverability_data.get("status")

                if status == "deliverable":
                    is_exist = True
                elif status == "undeliverable":
                    is_exist = False
                else:
                    is_exist = None

                return {"email": email, "is_exist": is_exist}
    except aiohttp.ClientError as e:
        logger.error(
            f"Email validation service request failed: {type(e).__name__}"
        )
        return {"email": email, "is_exist": None, "reason": "Service unavailable"}


@router.get("/email-exists")
async def check_user_exists(
    email: EmailStr, 
    user_service: Annotated[UserService, Depends(get_user_service)]
) -> dict:
    email_exists = await user_service.email_exists(str(email))
    return {"exists": email_exists}


@router.get("/username-exists")
async def check_username_exists(
    name: str,
    user_service: Annotated[UserService, Depends(get_user_service)]
) -> dict:
    name_exists = await user_service.name_exists(name)
    return {"exists": name_exists}