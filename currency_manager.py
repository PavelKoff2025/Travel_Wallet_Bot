from babel import Locale
from babel.numbers import get_territory_currencies

_RU_LOCALE = Locale.parse("ru")
_EN_LOCALE = Locale.parse("en")


def _normalize(text: str) -> str:
    normalized = " ".join(text.strip().lower().replace("ё", "е").split())
    return normalized


def _build_country_index() -> dict[str, str]:
    index: dict[str, str] = {}
    for locale in (_RU_LOCALE, _EN_LOCALE):
        for territory_code, territory_name in locale.territories.items():
            if len(territory_code) != 2 or not territory_code.isalpha():
                continue
            key = _normalize(str(territory_name))
            index[key] = territory_code

    aliases = {
        "сша": "US",
        "usa": "US",
        "америка": "US",
        "рф": "RU",
        "англия": "GB",
        "великобритания": "GB",
        "uk": "GB",
        "оаэ": "AE",
        "южная корея": "KR",
        "северная корея": "KP",
        "днр корея": "KP",
        "косово": "XK",
    }
    index.update(aliases)
    return index


COUNTRY_INDEX = _build_country_index()


def find_country_and_currency(country_name: str) -> tuple[str, str]:
    key = _normalize(country_name)
    territory_code = COUNTRY_INDEX.get(key)

    if not territory_code and len(key) == 2 and key.isalpha():
        territory_code = key.upper()

    if not territory_code:
        raise RuntimeError("Не удалось определить страну. Проверьте написание и попробуйте снова.")

    currencies = get_territory_currencies(territory_code, tender=True)
    if not currencies:
        raise RuntimeError("Для этой территории не найдена основная валюта.")

    country_name_ru = str(_RU_LOCALE.territories.get(territory_code) or territory_code)
    return country_name_ru, currencies[0].upper()
