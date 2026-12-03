from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import (
    Payment,
    ProceedWebhookEvent,
    Subscription,
    User,
)


class PaymentService:
    def __init__(self, db_session: AsyncSession):
        self.db_session = db_session

    async def create_coins_checkout(self, user: User, package: str) -> str:
        ...

    async def create_premium_checkout(self, user: User) -> str:
        ...

    async def process_webhook(
        self,
        payload: bytes,
        signature: str | None,
    ) -> None:
        ...

    async def sync_subscription(self, subscription: dict) -> None:
        ...
