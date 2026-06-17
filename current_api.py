import os
import requests
from dotenv import load_dotenv

load_dotenv()

API_URL = "http://api.exchangerate.host/convert"
API_KEY_ENV = "CURRENCY_API_KEY"


def _get_api_key() -> str:
    api_key = os.getenv(API_KEY_ENV)
    if not api_key:
        raise RuntimeError(f"Не задан {API_KEY_ENV}. Добавьте API-ключ в .env.")
    return api_key


def convert_currency(amount: float, from_currency: str, to_currency: str) -> dict:
    params = {
        "access_key": _get_api_key(),
        "from": from_currency.upper(),
        "to": to_currency.upper(),
        "amount": amount,
    }
    response = requests.get(API_URL, params=params, timeout=15)
    response.raise_for_status()
    data = response.json()

    if data.get("success") is False:
        error = data.get("error", {})
        raise RuntimeError(error.get("info") or "Ошибка API при конвертации валют.")

    return data


def get_current_rate(default: str = "USD", currencies: list[str] | None = None) -> dict:
    if currencies is None:
        currencies = ["EUR", "GBP", "JPY"]

    quotes: dict[str, float] = {}
    for target_currency in currencies:
        conversion = convert_currency(1, default, target_currency)
        result = conversion.get("result")
        if result is None:
            raise RuntimeError(f"API вернул ответ без result: {conversion}")
        quotes[f"{default.upper()}{target_currency.upper()}"] = float(result)

    return {"success": True, "source": default.upper(), "quotes": quotes}


if __name__ == "__main__":
    data = get_current_rate(default="RUB", currencies=["USD", "EUR", "GBP", "JPY", "CNY"])
    print(data["quotes"])