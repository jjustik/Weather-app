import json

import aiohttp
from redis.asyncio import Redis

from app.config import settings
from app.exceptions import ExternalAPIError
from app.logger import logger
from app.models.user import User
from app.utils.weather_utils import clean_text, get_country_code


class WeatherService:
    @staticmethod
    def _get_cache_key(user: User | None) -> str:
        if user is None:
            return "weather:guest"
        return f"weather:user:{user.id}"

    async def get_weather(
        self,
        city: str,
        user: User | None,
        redis_client: Redis,
    ) -> dict:
        city_key = city.lower().strip()
        cache_key = self._get_cache_key(user)

        cached_weather = await redis_client.hget(name=cache_key, key=city_key)
        if cached_weather:
            return json.loads(cached_weather)

        url = "https://api.openweathermap.org/data/2.5/weather"
        params = {
            "q": city,
            "appid": settings.api_key,
            "units": "metric",
        }

        async with aiohttp.ClientSession() as session:
            async with session.get(url, params=params) as response:
                if response.status != 200:
                    message = await response.text()
                    logger.error(
                        f"Failed to fetch weather data for city '{city}': "
                        f"{response.status}"
                    )
                    raise ExternalAPIError(
                        api_name="OpenWeatherMap",
                        status_code=response.status,
                        message=message,
                    )

                weather_data = await response.json()

        await redis_client.hset(
            name=cache_key,
            key=city_key,
            value=json.dumps(weather_data),
        )
        await redis_client.expire(
            name=cache_key,
            time=settings.weather_cache_expire,
        )

        return weather_data

    async def get_cached_weather(
        self,
        user: User | None,
        redis_client: Redis,
    ) -> dict:
        cache_key = self._get_cache_key(user)
        cached_data = await redis_client.hgetall(cache_key)

        if not cached_data:
            user_label = f"user {user.id}" if user is not None else "guest"
            logger.warning(f"No cached weather data found for {user_label}")
            raise ExternalAPIError(
                api_name="Redis",
                status_code=404,
                message="No cached weather data found",
            )

        return {
            city: json.loads(weather_info)
            for city, weather_info in cached_data.items()
        }

    async def search_city(self, query: str) -> list[dict]:
        url = "https://api.weatherapi.com/v1/search.json"
        params = {
            "key": settings.SearchAPIKey,
            "q": query,
        }

        async with aiohttp.ClientSession() as session:
            async with session.get(url, params=params) as response:
                if response.status != 200:
                    logger.error(
                        f"Failed to search city '{query}': {response.status}"
                    )
                    return []
                cities = await response.json()

        for city in cities:
            city.pop("url", None)
            city["name"] = clean_text(city.get("name"))
            city["region"] = clean_text(city.get("region"))
            city["country"] = clean_text(city.get("country"))

            country_code = get_country_code(city.get("country"))
            city["country_code"] = country_code
            city["flag"] = (
                f"https://flagcdn.com/w40/{country_code}.png"
                if country_code
                else None
            )

        return cities
