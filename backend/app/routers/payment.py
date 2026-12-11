from typing import Annotated

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_async_session
from app.models.user import User as UserModel
from app.services.payment_service import PaymentService
from app.utils.auth import get_current_user

router = APIRouter(prefix="/payment", tags=["Payment"])


def get_payment_service(
    db_session: Annotated[AsyncSession, Depends(get_async_session)],
) -> PaymentService:
    return PaymentService(db_session)


@router.post("/checkout/coins/{package}")
async def create_coins_checkout(
    package: str,
    current_user: Annotated[UserModel, Depends(get_current_user)],
    payment_service: Annotated[PaymentService, Depends(get_payment_service)],
) -> dict:
    checkout_url = await payment_service.create_coins_checkout(
        user=current_user,
        package=package,
    )
    return {"checkout_url": checkout_url}


@router.post("/webhooks/stripe")
async def stripe_webhook(
    request: Request,
    payment_service: Annotated[PaymentService, Depends(get_payment_service)],
) -> dict[str, str]:
    await payment_service.process_webhook(
        payload=await request.body(),
        signature=request.headers.get("stripe-signature"),
    )
    return {"status": "ok"}


@router.post("/chechkout/premium")
async def create_premium_checkout(
    current_user: Annotated[UserModel, Depends(get_current_user)],
    payment_service: Annotated[PaymentService, Depends(get_payment_service)],
) -> dict[str, str]:
    checkout_url = await payment_service.create_premium_checkout(
        user=current_user,
    )
    return {"checkout_url": checkout_url}
