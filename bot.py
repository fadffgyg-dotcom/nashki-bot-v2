import asyncio
import logging
import asyncpg
import os
from datetime import datetime, timedelta
from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import CommandStart
from aiogram.types import InlineKeyboardButton, LabeledPrice, Message, PreCheckoutQuery
from aiogram.utils.keyboard import InlineKeyboardBuilder

# --- НАСТРОЙКИ ---
BOT_TOKEN = os.getenv("BOT_TOKEN", "8973170752:AAFNowGkHPR0iWSEzkg6qJgBhJYanvmTPZU")
CHANNEL_ID = int(os.getenv("CHANNEL_ID", "-1003719014060"))
ADMIN_ID = int(os.getenv("ADMIN_ID", "8619760558"))
SUPPORT_CONTACT = "@Daffsvag"

# Railway сам подставит сюда ссылку, если ты добавишь переменную DATABASE_URL
DATABASE_URL = os.getenv("DATABASE_URL")

logging.basicConfig(level=logging.INFO)
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

async def init_db():
    if not DATABASE_URL:
        print("ОШИБКА: Нет DATABASE_URL. Добавь переменную на Railway.")
        return
    conn = await asyncpg.connect(DATABASE_URL)
    await conn.execute("""
        CREATE TABLE IF NOT EXISTS users (
            user_id BIGINT PRIMARY KEY,
            tariff TEXT,
            expires_at TIMESTAMP
        )
    """)
    await conn.close()

async def add_user(user_id: int, tariff: str, expires_at: datetime):
    conn = await asyncpg.connect(DATABASE_URL)
    await conn.execute(
        "INSERT INTO users (user_id, tariff, expires_at) VALUES ($1, $2, $3) ON CONFLICT (user_id) DO UPDATE SET tariff = $2, expires_at = $3",
        user_id, tariff, expires_at
    )
    await conn.close()

async def get_expired_users():
    conn = await asyncpg.connect(DATABASE_URL)
    users = await conn.fetch("SELECT user_id FROM users WHERE expires_at <= $1 AND tariff = 'month'", datetime.now())
    await conn.close()
    return [row['user_id'] for row in users]

async def remove_user(user_id: int):
    conn = await asyncpg.connect(DATABASE_URL)
    await conn.execute("DELETE FROM users WHERE user_id = $1", user_id)
    await conn.close()

def main_menu():
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="месяц VIP", callback_data="tariff_month"))
    builder.row(InlineKeyboardButton(text="вечный VIP", callback_data="tariff_eternal"))
    builder.row(InlineKeyboardButton(text="🛠 Техподдержка", callback_data="support"))
    return builder.as_markup()

@dp.message(CommandStart())
async def cmd_start(message: Message):
    await message.answer("Приветствуем в Няшки Вкусняшки!\n\nВыберите тариф:", reply_markup=main_menu())

@dp.callback_query(F.data == "support")
async def show_support(callback: types.CallbackQuery):
    await callback.message.edit_text(f"Поддержка: {SUPPORT_CONTACT}", reply_markup=main_menu())

@dp.callback_query(F.data.startswith("tariff_"))
async def show_tariff(callback: types.CallbackQuery):
    tariff_type = callback.data.split("_")[1]
    builder = InlineKeyboardBuilder()
    
    if tariff_type == "month":
        price = 150
        text = "Тариф: месяц VIP\nСтоимость: 150 ⭐\nСрок: 1 месяц"
    else:
        price = 999
        text = "Тариф: вечный VIP\nСтоимость: 999 ⭐\nСрок: навсегда"
        
    builder.row(InlineKeyboardButton(text=f"💳 Оплатить ({price} ⭐)", callback_data=f"pay_{tariff_type}"))
    builder.row(InlineKeyboardButton(text="👈 НАЗАД", callback_data="back_main"))
    await callback.message.edit_text(text, reply_markup=builder.as_markup())

@dp.callback_query(F.data == "back_main")
async def back_to_main(callback: types.CallbackQuery):
    await callback.message.edit_text("Выберите тариф:", reply_markup=main_menu())

@dp.callback_query(F.data.startswith("pay_"))
async def send_invoice(callback: types.CallbackQuery):
    tariff_type = callback.data.split("_")[1]
    price = 150 if tariff_type == "month" else 999
    title = "VIP на 1 месяц" if tariff_type == "month" else "Вечный VIP"
    
    await bot.send_invoice(
        chat_id=callback.message.chat.id,
        title=title,
        description=f"Оплата доступа: {title}",
        payload=tariff_type,
        provider_token="",
        currency="XTR",
        prices=[LabeledPrice(label=title, amount=price)],
    )
    await callback.answer()

@dp.pre_checkout_query()
async def pre_checkout(pre_checkout_query: PreCheckoutQuery):
    await bot.answer_pre_checkout_query(pre_checkout_query.id, ok=True)

@dp.message(F.successful_payment)
async def success_payment(message: Message):
    user_id = message.from_user.id
    tariff = message.successful_payment.invoice_payload
    
    try:
        link = await bot.create_chat_invite_link(chat_id=CHANNEL_ID, member_limit=1)
        
        if tariff == "month":
            expires_at = datetime.now() + timedelta(days=30)
            await add_user(user_id, tariff, expires_at)
            days_text = "на 30 дней"
        else:
            await add_user(user_id, tariff, datetime(9999, 12, 31))
            days_text = "навсегда"
            
        await message.answer(
            f"✅ Оплата прошла! Доступ выдан {days_text}.\n\n"
            f"Твоя ссылка (одноразовая):\n{link.invite_link}"
        )
        await bot.send_message(ADMIN_ID, f"💰 Новая оплата!\nЮзер: {user_id}\nТариф: {tariff}")
        
    except Exception as e:
        await message.answer(f"Ошибка выдачи ссылки: {e}")

async def check_expired():
    while True:
        await asyncio.sleep(3600) 
        try:
            expired_users = await get_expired_users()
            for user_id in expired_users:
                try:
                    await bot.ban_chat_member(chat_id=CHANNEL_ID, user_id=user_id)
                    await bot.unban_chat_member(chat_id=CHANNEL_ID, user_id=user_id)
                    await remove_user(user_id)
                    await bot.send_message(user_id, "⏰ Твой VIP на месяц закончился. Продлить можно в боте.")
                except Exception:
                    pass
        except Exception as e:
            print(f"Ошибка в автокике: {e}")

async def main():
    await init_db()
    asyncio.create_task(check_expired())
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())