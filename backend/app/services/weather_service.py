from redis.asyncio import Redis

from app.models.user import User


class WeatherService:
    async def get_weather(
        self,
        city: str,
        user: User | None,
        redis_client: Redis,
    ) -> dict:
        ...

    async def get_cached_weather(
        self,
        user: User | None,
        redis_client: Redis,
    ) -> dict:
        ...

    async def search_city(self, query: str) -> list[dict]:
        ...
