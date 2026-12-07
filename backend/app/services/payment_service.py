from datetime import datetime, timezone
from typing import Any
from uuid import UUID

import stripe
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.exceptions import (
    AlreadyPremiumException,
    InvalidCoinPackageException,
    InvalidStripeSignatureException,
)
from app.logger import logger
from app.models.user import (
    Payment,
    ProceedWebhookEvent,
    Subscription,
    User,
)

stripe.api_key = settings.stripe_secret_key

PREMIUM_STATUSES = {"active", "trialing", "past_due"}

COIN_PACKAGES = {
    "coins_1000": {
        "price_id": settings.stripe_price_coins_1000,
        "coins": 1000,
    },
    "coins_5000": {
        "price_id": settings.stripe_price_coins_5000,
        "coins": 5000,
    },
    "coins_10000": {
        "price_id": settings.stripe_price_coins_10000,
        "coins": 10000,
    },
}

SUCCESS_URL = "https://justik-weather.vercel.app/success"
CANCEL_URL = "https://justik-weather.vercel.app/cancel"


class PaymentService:
    def __init__(self, db_session: AsyncSession):
        self.db_session = db_session

    async def create_coins_checkout(self, user: User, package: str) -> str:
        package_info = COIN_PACKAGES.get(package)
        if package_info is None:
            raise InvalidCoinPackageException(package)

        checkout = await stripe.checkout.Session.create_async(
            mode="payment",
            line_items=[{"price": package_info["price_id"], "quantity": 1}],
            success_url=SUCCESS_URL,
            cancel_url=CANCEL_URL,
            client_reference_id=str(user.id),
            metadata={"package": package, "type": "coins"},
        )

        if not checkout.url:
            raise RuntimeError("Stripe checkout session did not include a URL")

        logger.info(f"Checkout session created for user {user.id}, package {package}")
        return checkout.url

    async def create_premium_checkout(self, user: User) -> str:
        if user.is_premium:
            raise AlreadyPremiumException()

        premium_price_id = getattr(settings, "stripe_price_premium", None)
        if not premium_price_id:
            raise RuntimeError(
                "Missing stripe_price_premium setting in app.config.Settings"
            )

        result = await self.db_session.execute(
            select(Subscription)
            .where(Subscription.user_id == user.id)
            .order_by(Subscription.updated_at.desc())
            .limit(1)
        )
        previous_subscription = result.scalar_one_or_none()

        if previous_subscription is not None:
            customer_id = previous_subscription.stripe_customer_id
        else:
            customer = await stripe.Customer.create_async(
                email=user.email,
                metadata={"user_id": str(user.id)},
            )
            customer_id = customer.id

        checkout = await stripe.checkout.Session.create_async(
            mode="subscription",
            customer=customer_id,
            line_items=[{"price": premium_price_id, "quantity": 1}],
            success_url=SUCCESS_URL,
            cancel_url=CANCEL_URL,
            client_reference_id=str(user.id),
            metadata={"type": "premium"},
            subscription_data={"metadata": {"user_id": str(user.id)}},
        )

        if not checkout.url:
            raise RuntimeError("Stripe checkout session did not include a URL")

        logger.info(f"Premium checkout created for user {user.id}")
        return checkout.url

    async def process_webhook(
        self,
        payload: bytes,
        signature: str | None,
    ) -> None:
        try:
            event = stripe.Webhook.construct_event(
                payload,
                signature,
                settings.stripe_webhook_secret,
            )
        except (stripe.SignatureVerificationError, ValueError) as error:
            logger.warning("Invalid Stripe webhook signature or payload")
            raise InvalidStripeSignatureException() from error

        event_id = event["id"]
        existing = await self.db_session.execute(
            select(ProceedWebhookEvent).where(
                ProceedWebhookEvent.stripe_event_id == event_id
            )
        )
        if existing.scalar_one_or_none() is not None:
            return

        event_type = event["type"]
        data = event["data"]["object"]

        if event_type == "checkout.session.completed" and data.get("mode") == "payment":
            await self._process_coin_checkout(data)
        elif event_type in {
            "customer.subscription.created",
            "customer.subscription.updated",
            "customer.subscription.deleted",
        }:
            await self.sync_subscription(data)

        self.db_session.add(
            ProceedWebhookEvent(
                stripe_event_id=event_id,
                processed_at=datetime.now(timezone.utc).replace(tzinfo=None),
            )
        )
        await self.db_session.commit()

    async def _process_coin_checkout(self, checkout: Any) -> None:
        user_id_value = checkout.get("client_reference_id")
        package = (checkout.get("metadata") or {}).get("package")
        package_info = COIN_PACKAGES.get(package)

        if package_info is None:
            raise InvalidCoinPackageException(str(package))

        try:
            user_id = UUID(user_id_value)
        except (TypeError, ValueError) as error:
            raise ValueError("Invalid user ID in Stripe checkout session") from error

        result = await self.db_session.execute(
            select(User).where(User.id == user_id)
        )
        user = result.scalar_one_or_none()

        if user is None:
            logger.warning(f"Coin checkout references unknown user {user_id}")
            return

        coins = package_info["coins"]
        if user.is_premium:
            coins = coins * 110 // 100

        amount_total = checkout.get("amount_total")
        if amount_total is None:
            raise ValueError("Stripe checkout session is missing amount_total")

        user.coins_balance += coins
        self.db_session.add(
            Payment(
                user_id=user.id,
                stripe_session_id=checkout["id"],
                type="coins",
                amount=amount_total / 100,
                status="completed",
                created_at=datetime.now(timezone.utc).replace(tzinfo=None),
            )
        )
        logger.info(f"Added {coins} coins to user {user.id}")

    async def sync_subscription(self, subscription: dict[str, Any]) -> None:
        customer_id = subscription["customer"]
        result = await self.db_session.execute(
            select(Subscription).where(
                Subscription.stripe_customer_id == customer_id
            )
        )
        db_subscription = result.scalar_one_or_none()

        if db_subscription is not None:
            user = await self.db_session.get(User, db_subscription.user_id)
        else:
            user_id_value = (subscription.get("metadata") or {}).get("user_id")
            try:
                user_id = UUID(user_id_value)
            except (TypeError, ValueError):
                logger.warning(
                    f"Subscription event for unknown customer {customer_id}"
                )
                return

            user = await self.db_session.get(User, user_id)

        if user is None:
            logger.warning(
                f"Subscription event references missing user for customer {customer_id}"
            )
            return

        now = datetime.now(timezone.utc).replace(tzinfo=None)
        if db_subscription is None:
            db_subscription = Subscription(
                user_id=user.id,
                stripe_customer_id=customer_id,
                stripe_subscription_id=subscription["id"],
                created_at=now,
            )
            self.db_session.add(db_subscription)

        db_subscription.stripe_subscription_id = subscription["id"]
        db_subscription.status = subscription["status"]
        db_subscription.current_period_end = self._get_period_end(subscription)
        db_subscription.updated_at = now
        user.is_premium = subscription["status"] in PREMIUM_STATUSES

        logger.info(
            f"Subscription {subscription['id']} -> {subscription['status']}, "
            f"is_premium={user.is_premium}"
        )

    @staticmethod
    def _get_period_end(subscription: dict[str, Any]) -> datetime:
        timestamp = subscription.get("current_period_end")
        if timestamp is None:
            timestamp = subscription["items"]["data"][0]["current_period_end"]

        return datetime.fromtimestamp(timestamp, tz=timezone.utc).replace(tzinfo=None)
