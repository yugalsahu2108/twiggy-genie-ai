from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch

from app.modules.genie.weather import WeatherSnapshot, current_weather


class WeatherSuggestionTests(IsolatedAsyncioTestCase):
    async def test_unknown_city_falls_back_without_network(self):
        self.assertIsNone(await current_weather("Atlantis"))

    async def test_weather_is_cached(self):
        response = MagicMock()
        response.raise_for_status.return_value = None
        response.json.return_value = {"current": {"temperature_2m": 24, "weather_code": 61, "precipitation": 1}}
        client = AsyncMock()
        client.get.return_value = response
        client.__aenter__.return_value = client
        client.__aexit__.return_value = False
        with patch("app.modules.genie.weather.httpx.AsyncClient", return_value=client):
            first = await current_weather("Test weather city", 19.0, 73.0)
            second = await current_weather("Test weather city", 19.0, 73.0)
        self.assertIsInstance(first, WeatherSnapshot)
        self.assertEqual(first, second)
        client.get.assert_awaited_once()
