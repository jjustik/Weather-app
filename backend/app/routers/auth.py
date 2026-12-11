from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Cookie, Depends, Request, Response, status
from fastapi.security import OAuth2PasswordRequestForm

from app.services.auth_service import AuthService, get_auth_service
from app.redis import get_redis
from app.logger import logger
from app.models.user import User as UserModel
from app.exceptions import (
    InvalidCredentialsException,
    InvalidRefreshTokenException,
    RefreshTokenNotProvidedException,
)
from app.utils.auth import (
    get_current_user,
    set_access_token_cookie,
    set_refresh_token_cookie,
)
from app.schemas.users import (
    ForgotPasswordRequest,
    ResetPasswordRequest,
    UserCreate,
)

DEFAULT_AVATAR_URL = "/media/default-avatar.jpg"

router = APIRouter(tags=["Auth"])

# убрать?
def check_is_production(request: Request) -> bool:
    base_url = str(request.base_url)
    return "localhost" not in base_url and "127.0.0.1" not in base_url


@router.post("/registration")
async def register_user(
    request: Request,
    response: Response,
    user: UserCreate,
    auth_service: Annotated[AuthService, Depends(get_auth_service)]
):

    new_user = await auth_service.register_user(
        email=str(user.email),
        password=user.password,
    )

    access_token, refresh_token = await auth_service.get_auth_tokens(new_user)

    is_production = check_is_production(request)

    await set_access_token_cookie(response, access_token, is_production)
    await set_refresh_token_cookie(response, refresh_token, is_production)

    return {
        "user": {
            "id": new_user.id,
            "name": new_user.name,
            "email": new_user.email,
            "avatar_url": new_user.avatar_url or DEFAULT_AVATAR_URL,
        }
    }


@router.post("/login")
async def login_user(
    request: Request, 
    response: Response,
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()], 
    auth_service: Annotated[AuthService, Depends(get_auth_service)]
):
    user = await auth_service.authenticate_user(
        email=form_data.username,
        password=form_data.password)

    if not user:
        logger.warning("Incorrect email or password")
        raise InvalidCredentialsException()

    access_token, refresh_token = await auth_service.get_auth_tokens(user)

    is_production = check_is_production(request)

    await set_access_token_cookie(response, access_token, is_production)
    await set_refresh_token_cookie(response, refresh_token, is_production)

    return {"Message": "Logged in"}


@router.post("/forgot-password", status_code=status.HTTP_200_OK)
async def forgot_password(
    data: ForgotPasswordRequest,
    background_tasks: BackgroundTasks,
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
    redis = Depends(get_redis)
):
    await auth_service.request_password_reset(
        email=str(data.email),
        redis_client=redis,
        background_tasks=background_tasks,
    )

    return {"message": "If the email exists, a reset link has been sent."}


@router.post("/reset-password", status_code=status.HTTP_200_OK)
async def reset_password(
    data: ResetPasswordRequest,
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
    redis=Depends(get_redis),
):
    await auth_service.reset_password(
        reset_token=data.token,
        new_password=data.new_password,
        redis_client=redis,
    )

    return {"message": "Password successfully reset."}


@router.post("/refresh", status_code=status.HTTP_200_OK)
async def refresh_token(
    request: Request,
    response: Response,
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
    refresh_token: Annotated[str | None, Cookie()] = None,
):

    try:
        new_access_token, new_refresh_token = await auth_service.refresh_tokens(
            refresh_token
        )
    except InvalidRefreshTokenException:
        response.delete_cookie("access_token", path="/")
        response.delete_cookie("refresh_token", path="/")
        raise

    is_production = check_is_production(request)

    await set_access_token_cookie(response, new_access_token, is_production)
    await set_refresh_token_cookie(response, new_refresh_token, is_production)

    return {"message": "Tokens refreshed successfully."}


@router.put("/logout", status_code=status.HTTP_200_OK)
async def logout_user(
    response: Response,
    current_user: Annotated[UserModel, Depends(get_current_user)],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
):
    await auth_service.logout_user(current_user)

    response.delete_cookie("access_token", path="/")
    response.delete_cookie("refresh_token", path="/")

    return {"message": "Logged out successfully."}