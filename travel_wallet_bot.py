import os
from datetime import datetime
from decimal import Decimal, InvalidOperation

import telebot
from dotenv import load_dotenv
from telebot.types import InlineKeyboardButton, InlineKeyboardMarkup

from currency_manager import find_country_and_currency
from current_api import convert_currency
from database import Expense, SessionLocal, Trip, init_db

load_dotenv()

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
if not BOT_TOKEN:
    raise RuntimeError("Не задан TELEGRAM_BOT_TOKEN в .env")

bot = telebot.TeleBot(BOT_TOKEN)

pending_states: dict[int, dict] = {}
pending_expenses: dict[int, dict] = {}
LOW_BALANCE_RUB = Decimal("5000")
EXPENSE_CATEGORIES = [
    "Питание",
    "Такси",
    "Экскурсии",
    "Покупки",
    "Транспорт",
    "Проживание",
]


def parse_amount(text: str) -> Decimal | None:
    normalized = text.replace(",", ".").strip()
    try:
        amount = Decimal(normalized)
    except InvalidOperation:
        return None
    if amount <= 0:
        return None
    return amount


def fmt_money(value: float | Decimal) -> str:
    return f"{Decimal(value):,.2f}".replace(",", " ")


def get_balance_rub_equivalent(trip: Trip) -> Decimal | None:
    if trip.home_currency.upper() == "RUB":
        return Decimal(str(trip.balance_home))
    try:
        conversion = convert_currency(float(trip.balance_home), trip.home_currency, "RUB")
        result = conversion.get("result")
        if result is None:
            return None
        return Decimal(str(result))
    except Exception:
        return None


def low_balance_warning_text(trip: Trip) -> str | None:
    rub_equivalent = get_balance_rub_equivalent(trip)
    if rub_equivalent is None:
        return None
    if rub_equivalent < LOW_BALANCE_RUB:
        return (
            "⚠️ Внимание: денег осталось мало.\n"
            f"Остаток примерно {fmt_money(rub_equivalent)} RUB (меньше {fmt_money(LOW_BALANCE_RUB)} RUB)."
        )
    return None


def main_menu_keyboard() -> InlineKeyboardMarkup:
    keyboard = InlineKeyboardMarkup(row_width=2)
    keyboard.add(InlineKeyboardButton("🆕 Создать путешествие", callback_data="menu_newtrip"))
    keyboard.add(
        InlineKeyboardButton("🌍 Мои путешествия", callback_data="menu_trips"),
        InlineKeyboardButton("💰 Баланс", callback_data="menu_balance"),
    )
    keyboard.add(
        InlineKeyboardButton("📊 История расходов", callback_data="menu_history"),
        InlineKeyboardButton("💱 Изменить курс", callback_data="menu_setrate"),
    )
    return keyboard


def yes_no_keyboard(yes_cb: str, no_cb: str) -> InlineKeyboardMarkup:
    keyboard = InlineKeyboardMarkup()
    keyboard.add(
        InlineKeyboardButton("✅ Да", callback_data=yes_cb),
        InlineKeyboardButton("❌ Нет", callback_data=no_cb),
    )
    return keyboard


def expense_category_keyboard() -> InlineKeyboardMarkup:
    keyboard = InlineKeyboardMarkup(row_width=2)
    buttons = [InlineKeyboardButton(category, callback_data=f"expcat_{category}") for category in EXPENSE_CATEGORIES]
    keyboard.add(*buttons)
    keyboard.add(InlineKeyboardButton("✍️ Другая категория", callback_data="expcat_custom"))
    return keyboard


def ask_expense_confirm(chat_id: int, trip: Trip, payload: dict) -> None:
    bot.send_message(
        chat_id,
        f"{fmt_money(payload['amount_dest'])} {trip.dest_currency} = {fmt_money(payload['amount_home'])} {trip.home_currency}\n"
        f"Категория: {payload.get('category', 'Другое')}\n"
        "Учесть как расход?",
        reply_markup=yes_no_keyboard("expense_yes", "expense_no"),
    )


def get_active_trip(user_id: int) -> Trip | None:
    with SessionLocal() as session:
        return (
            session.query(Trip)
            .filter(Trip.user_id == user_id, Trip.is_active.is_(True))
            .order_by(Trip.id.desc())
            .first()
        )


def set_active_trip(user_id: int, trip_id: int) -> bool:
    with SessionLocal() as session:
        trip = session.query(Trip).filter(Trip.id == trip_id, Trip.user_id == user_id).first()
        if not trip:
            return False
        session.query(Trip).filter(Trip.user_id == user_id).update({Trip.is_active: False})
        trip.is_active = True
        session.commit()
        return True


def show_main_menu(chat_id: int) -> None:
    bot.send_message(chat_id, "Выберите действие:", reply_markup=main_menu_keyboard())


def start_new_trip(chat_id: int, user_id: int) -> None:
    pending_states[user_id] = {"flow": "new_trip", "step": "trip_name"}
    bot.send_message(chat_id, "Давайте создадим новое путешествие! Как назовём его?")


def show_trips(chat_id: int, user_id: int) -> None:
    with SessionLocal() as session:
        trips = session.query(Trip).filter(Trip.user_id == user_id).order_by(Trip.id.desc()).all()
    if not trips:
        bot.send_message(chat_id, "У вас пока нет путешествий.")
        return

    keyboard = InlineKeyboardMarkup()
    for trip in trips:
        marker = "🟢 " if trip.is_active else ""
        title = f"{marker}{trip.name} ({trip.home_currency}->{trip.dest_currency})"
        keyboard.add(InlineKeyboardButton(title, callback_data=f"trip_select_{trip.id}"))

    bot.send_message(chat_id, "Ваши путешествия (нажмите, чтобы активировать):", reply_markup=keyboard)


def show_balance(chat_id: int, user_id: int) -> None:
    trip = get_active_trip(user_id)
    if not trip:
        bot.send_message(chat_id, "Сначала создайте и выберите активное путешествие.")
        return

    text = (
        f"Активное путешествие: {trip.name}\n"
        f"Остаток: {fmt_money(trip.balance_dest)} {trip.dest_currency} = "
        f"{fmt_money(trip.balance_home)} {trip.home_currency}\n"
        f"Курс: 1 {trip.home_currency} = {fmt_money(trip.rate)} {trip.dest_currency}"
    )
    warning = low_balance_warning_text(trip)
    if warning:
        text += f"\n\n{warning}"
    bot.send_message(chat_id, text)


def show_history(chat_id: int, user_id: int) -> None:
    trip = get_active_trip(user_id)
    if not trip:
        bot.send_message(chat_id, "Сначала создайте и выберите активное путешествие.")
        return

    with SessionLocal() as session:
        expenses = (
            session.query(Expense)
            .filter(Expense.user_id == user_id, Expense.trip_id == trip.id)
            .order_by(Expense.id.desc())
            .limit(15)
            .all()
        )

    if not expenses:
        bot.send_message(chat_id, "В этом путешествии пока нет расходов.")
        return

    lines = [f"История расходов для «{trip.name}»:"]
    for item in expenses:
        timestamp = item.created_at.strftime("%d.%m %H:%M")
        lines.append(
            f"{timestamp} [{item.category}]: {fmt_money(item.amount_dest)} {trip.dest_currency} "
            f"= {fmt_money(item.amount_home)} {trip.home_currency}"
        )
    bot.send_message(chat_id, "\n".join(lines))


def ask_new_rate(chat_id: int, user_id: int) -> None:
    trip = get_active_trip(user_id)
    if not trip:
        bot.send_message(chat_id, "Сначала создайте и выберите активное путешествие.")
        return
    pending_states[user_id] = {"flow": "set_rate", "trip_id": trip.id}
    bot.send_message(
        chat_id,
        f"Введите новый курс для «{trip.name}» в формате:\n"
        f"1 {trip.home_currency} = ? {trip.dest_currency}",
    )


def handle_new_trip_input(message: telebot.types.Message, state: dict) -> None:
    user_id = message.from_user.id
    chat_id = message.chat.id
    text = message.text.strip()

    if state["step"] == "trip_name":
        if len(text) < 2:
            bot.send_message(chat_id, "Название слишком короткое. Введите название от 2 символов.")
            return
        state["trip_name"] = text
        state["step"] = "home_country"
        bot.send_message(chat_id, "Введите страну отправления (например: Россия):")
        return

    if state["step"] == "home_country":
        try:
            home_country, home_currency = find_country_and_currency(text)
        except Exception:
            bot.send_message(chat_id, "Не удалось распознать страну. Попробуйте написать название на русском.")
            return

        state["home_country"] = home_country
        state["home_currency"] = home_currency
        state["step"] = "dest_country"
        bot.send_message(
            chat_id,
            f"Страна отправления: {home_country}, валюта: {home_currency}.\n"
            "Теперь введите страну назначения:",
        )
        return

    if state["step"] == "dest_country":
        try:
            dest_country, dest_currency = find_country_and_currency(text)
        except Exception:
            bot.send_message(chat_id, "Не удалось распознать страну назначения. Попробуйте написать на русском.")
            return

        state["dest_country"] = dest_country
        state["dest_currency"] = dest_currency

        try:
            conversion = convert_currency(1, state["home_currency"], state["dest_currency"])
            suggested_rate = Decimal(str(conversion["result"]))
        except Exception as error:
            bot.send_message(chat_id, f"Не удалось получить курс из API: {error}")
            return

        state["suggested_rate"] = suggested_rate
        state["rate"] = suggested_rate
        state["rate_source"] = "api"
        state["step"] = "confirm_rate"

        bot.send_message(
            chat_id,
            f"Маршрут: {state['home_country']} -> {state['dest_country']}\n"
            f"Валюты: {state['home_currency']} -> {state['dest_currency']}\n"
            f"Текущий курс: 1 {state['home_currency']} = {fmt_money(suggested_rate)} {state['dest_currency']}\n"
            "Подходит курс?",
            reply_markup=yes_no_keyboard("rate_yes", "rate_no"),
        )
        return

    if state["step"] == "manual_rate":
        amount = parse_amount(text)
        if amount is None:
            bot.send_message(chat_id, "Введите число больше 0, например 12.75")
            return
        state["rate"] = amount
        state["rate_source"] = "manual"
        state["step"] = "initial_amount"
        bot.send_message(
            chat_id,
            f"Курс сохранен: 1 {state['home_currency']} = {fmt_money(amount)} {state['dest_currency']}.\n"
            f"Введите стартовую сумму в {state['home_currency']}:",
        )
        return

    if state["step"] == "initial_amount":
        initial_home = parse_amount(text)
        if initial_home is None:
            bot.send_message(chat_id, "Введите корректную сумму больше 0.")
            return

        try:
            initial_conversion = convert_currency(
                float(initial_home),
                state["home_currency"],
                state["dest_currency"],
            )
            initial_dest = Decimal(str(initial_conversion["result"]))
        except Exception as error:
            bot.send_message(chat_id, f"Не удалось выполнить стартовую конвертацию через API: {error}")
            return

        name = state.get("trip_name") or f"{state['home_country']} -> {state['dest_country']}"
        with SessionLocal() as session:
            session.query(Trip).filter(Trip.user_id == user_id).update({Trip.is_active: False})
            session.add(
                Trip(
                    user_id=user_id,
                    name=name,
                    home_country=state["home_country"],
                    dest_country=state["dest_country"],
                    home_currency=state["home_currency"],
                    dest_currency=state["dest_currency"],
                    rate=float(state["rate"]),
                    rate_source=state["rate_source"],
                    balance_home=float(initial_home),
                    balance_dest=float(initial_dest),
                    is_active=True,
                    created_at=datetime.now(),
                )
            )
            session.commit()

        pending_states.pop(user_id, None)
        bot.send_message(
            chat_id,
            f"Путешествие «{name}» создано.\n"
            f"Стартовый баланс: {fmt_money(initial_dest)} {state['dest_currency']} = "
            f"{fmt_money(initial_home)} {state['home_currency']}.",
        )
        show_main_menu(chat_id)


@bot.message_handler(commands=["start"])
def command_start(message: telebot.types.Message) -> None:
    text = (
        "👋 Привет! Я ваш личный помощник для учёта расходов в путешествиях.\n"
        "Создайте новое путешествие, чтобы начать отслеживать расходы."
    )
    bot.send_message(message.chat.id, text)
    show_main_menu(message.chat.id)


@bot.message_handler(commands=["newtrip"])
def command_newtrip(message: telebot.types.Message) -> None:
    start_new_trip(message.chat.id, message.from_user.id)


@bot.message_handler(commands=["switch"])
def command_switch(message: telebot.types.Message) -> None:
    show_trips(message.chat.id, message.from_user.id)


@bot.message_handler(commands=["balance"])
def command_balance(message: telebot.types.Message) -> None:
    show_balance(message.chat.id, message.from_user.id)


@bot.message_handler(commands=["history"])
def command_history(message: telebot.types.Message) -> None:
    show_history(message.chat.id, message.from_user.id)


@bot.message_handler(commands=["setrate"])
def command_setrate(message: telebot.types.Message) -> None:
    ask_new_rate(message.chat.id, message.from_user.id)


@bot.callback_query_handler(func=lambda call: True)
def callbacks(call: telebot.types.CallbackQuery) -> None:
    user_id = call.from_user.id
    chat_id = call.message.chat.id
    data = call.data

    if data == "menu_newtrip":
        start_new_trip(chat_id, user_id)
    elif data == "menu_trips":
        show_trips(chat_id, user_id)
    elif data == "menu_balance":
        show_balance(chat_id, user_id)
    elif data == "menu_history":
        show_history(chat_id, user_id)
    elif data == "menu_setrate":
        ask_new_rate(chat_id, user_id)
    elif data == "rate_yes":
        state = pending_states.get(user_id)
        if state and state.get("flow") == "new_trip":
            state["rate"] = state["suggested_rate"]
            state["rate_source"] = "api"
            state["step"] = "initial_amount"
            bot.send_message(chat_id, f"Введите стартовую сумму в {state['home_currency']}:")
    elif data == "rate_no":
        state = pending_states.get(user_id)
        if state and state.get("flow") == "new_trip":
            state["step"] = "manual_rate"
            bot.send_message(
                chat_id,
                f"Введите свой курс в формате:\n1 {state['home_currency']} = ? {state['dest_currency']}",
            )
    elif data.startswith("trip_select_"):
        trip_id = int(data.split("_")[-1])
        if set_active_trip(user_id, trip_id):
            bot.send_message(chat_id, "Активное путешествие переключено.")
            show_balance(chat_id, user_id)
        else:
            bot.send_message(chat_id, "Путешествие не найдено.")
    elif data == "expense_yes":
        payload = pending_expenses.pop(user_id, None)
        if not payload:
            bot.send_message(chat_id, "Расход не найден. Отправьте сумму еще раз.")
        else:
            with SessionLocal() as session:
                trip = (
                    session.query(Trip)
                    .filter(Trip.id == payload["trip_id"], Trip.user_id == user_id, Trip.is_active.is_(True))
                    .first()
                )
                if not trip:
                    bot.send_message(chat_id, "Активное путешествие изменилось. Повторите расход.")
                else:
                    amount_dest = float(payload["amount_dest"])
                    amount_home = float(payload["amount_home"])
                    session.add(
                        Expense(
                            user_id=user_id,
                            trip_id=trip.id,
                            amount_dest=amount_dest,
                            amount_home=amount_home,
                            category=payload.get("category", "Другое"),
                            created_at=datetime.now(),
                        )
                    )
                    trip.balance_dest -= amount_dest
                    trip.balance_home -= amount_home
                    session.commit()
                    bot.send_message(
                        chat_id,
                        f"Расход учтен.\nОстаток: {fmt_money(trip.balance_dest)} {trip.dest_currency} = "
                        f"{fmt_money(trip.balance_home)} {trip.home_currency}",
                    )
                    warning = low_balance_warning_text(trip)
                    if warning:
                        bot.send_message(chat_id, warning)
    elif data == "expense_no":
        pending_expenses.pop(user_id, None)
        state = pending_states.get(user_id)
        if state and state.get("flow") == "expense_category_custom":
            pending_states.pop(user_id, None)
        bot.send_message(chat_id, "Ок, расход не добавлен.")
    elif data.startswith("expcat_"):
        payload = pending_expenses.get(user_id)
        if not payload:
            bot.send_message(chat_id, "Сначала отправьте сумму расхода.")
        elif data == "expcat_custom":
            pending_states[user_id] = {"flow": "expense_category_custom"}
            bot.send_message(chat_id, "Введите свою категорию расхода:")
        else:
            category = data.replace("expcat_", "", 1)
            payload["category"] = category
            trip = get_active_trip(user_id)
            if not trip:
                bot.send_message(chat_id, "Активное путешествие не найдено.")
            else:
                ask_expense_confirm(chat_id, trip, payload)

    bot.answer_callback_query(call.id)


@bot.message_handler(content_types=["text"])
def text_router(message: telebot.types.Message) -> None:
    user_id = message.from_user.id
    chat_id = message.chat.id
    text = message.text.strip()

    state = pending_states.get(user_id)
    if state:
        if state.get("flow") == "new_trip":
            handle_new_trip_input(message, state)
            return
        if state.get("flow") == "expense_category_custom":
            payload = pending_expenses.get(user_id)
            if not payload:
                pending_states.pop(user_id, None)
                bot.send_message(chat_id, "Сначала отправьте сумму расхода.")
                return
            category = text.strip()
            if len(category) < 2:
                bot.send_message(chat_id, "Категория слишком короткая. Введите минимум 2 символа.")
                return
            payload["category"] = category
            pending_states.pop(user_id, None)
            trip = get_active_trip(user_id)
            if not trip:
                bot.send_message(chat_id, "Активное путешествие не найдено.")
                return
            ask_expense_confirm(chat_id, trip, payload)
            return
        if state.get("flow") == "set_rate":
            new_rate = parse_amount(text)
            if new_rate is None:
                bot.send_message(chat_id, "Введите корректный курс, например 12.5")
                return
            with SessionLocal() as session:
                trip = session.query(Trip).filter(Trip.id == state["trip_id"], Trip.user_id == user_id).first()
                if trip:
                    trip.rate = float(new_rate)
                    trip.rate_source = "manual"
                    session.commit()
            pending_states.pop(user_id, None)
            bot.send_message(chat_id, "Курс обновлен.")
            show_balance(chat_id, user_id)
            return

    amount_dest = parse_amount(text)
    if amount_dest is None:
        bot.send_message(
            chat_id,
            "Я понимаю либо команды, либо число расхода.\n"
            "Нажмите кнопку меню или отправьте сумму, например 100.",
            reply_markup=main_menu_keyboard(),
        )
        return

    trip = get_active_trip(user_id)
    if not trip:
        bot.send_message(chat_id, "Сначала создайте путешествие и сделайте его активным.")
        return

    try:
        conversion = convert_currency(float(amount_dest), trip.dest_currency, trip.home_currency)
        amount_home = Decimal(str(conversion["result"]))
    except Exception as error:
        bot.send_message(chat_id, f"Не удалось конвертировать сумму через API: {error}")
        return

    pending_expenses[user_id] = {
        "trip_id": trip.id,
        "amount_dest": amount_dest,
        "amount_home": amount_home,
    }

    if amount_dest > Decimal(str(trip.balance_dest)) or amount_home > Decimal(str(trip.balance_home)):
        bot.send_message(
            chat_id,
            "⚠️ Внимание: запланированный расход превышает текущий баланс путешествия. "
            "Вы можете продолжить, но остаток станет отрицательным.",
        )

    bot.send_message(
        chat_id,
        f"{fmt_money(amount_dest)} {trip.dest_currency} = {fmt_money(amount_home)} {trip.home_currency}\n"
        "Выберите категорию расхода:",
        reply_markup=expense_category_keyboard(),
    )


def main() -> None:
    init_db()
    print("Bot started. Send /start to your bot in Telegram.")
    bot.infinity_polling(skip_pending=False)


if __name__ == "__main__":
    main()
