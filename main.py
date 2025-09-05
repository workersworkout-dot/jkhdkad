import requests
import m3u8
from urllib.parse import urljoin, urlparse
import sys
import os
import logging
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes
from flask import Flask
from threading import Thread

# --- Veb-server qismi (Replit'da 24/7 ishlashi uchun) ---
app = Flask('')

@app.route('/')
def home():
    return "Bot ishlamoqda!"

def run_flask():
  app.run(host='0.0.0.0', port=8080)

def keep_alive():
    t = Thread(target=run_flask)
    t.start()
# ---------------------------------------------------------


# Loglashni sozlash (xatoliklarni kuzatish uchun)
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# BotFather'dan olingan tokenni Replit'ning "Secrets" bo'limiga yozing
# O'zgaruvchi nomi: TOKEN
TOKEN = os.environ.get('TOKEN')
if not TOKEN:
    print("Xatolik: Bot tokeni topilmadi! Iltimos, Replit'ning Secrets bo'limiga TOKEN'ni qo'shing.")
    sys.exit(1)


async def download_video(url, output_filename, status_message, context: ContextTypes.DEFAULT_TYPE):
    """
    Berilgan M3U8 URL manzilidan videoni yuklab oladi va uni bitta faylga saqlaydi.
    Yuklash jarayonini Telegram'ga xabar qilib yuborib turadi.
    """
    try:
        # M3U8 pleylistni olish
        await context.bot.edit_message_text(chat_id=status_message.chat_id, message_id=status_message.message_id, text="Playlist fayli olinmoqda...")
        response = requests.get(url, timeout=15, headers={'User-Agent': 'Mozilla/5.0'})
        response.raise_for_status()

        # Pleylistni tahlil qilish
        main_playlist = m3u8.loads(response.text)
        playlist_url = url
        media_playlist = main_playlist

        # Agar bu asosiy pleylist bo'lsa, eng yuqori sifatlisini tanlaymiz
        if main_playlist.is_variant:
            await context.bot.edit_message_text(chat_id=status_message.chat_id, message_id=status_message.message_id, text="Asosiy playlist topildi, eng yuqori sifat tanlanmoqda...")
            best_playlist = sorted(main_playlist.playlists, key=lambda p: p.stream_info.bandwidth, reverse=True)[0]
            playlist_url = urljoin(url, best_playlist.uri)
            
            response = requests.get(playlist_url, timeout=15, headers={'User-Agent': 'Mozilla/5.0'})
            response.raise_for_status()
            media_playlist = m3u8.loads(response.text)
        
        media_playlist.base_uri = playlist_url
        total_segments = len(media_playlist.segments)
        await context.bot.edit_message_text(chat_id=status_message.chat_id, message_id=status_message.message_id, text=f"Jami segmentlar soni: {total_segments}")

        # Video segmentlarini yuklab olish va faylga yozish
        last_reported_progress = -1
        with open(output_filename, 'wb') as f:
            for i, segment in enumerate(media_playlist.segments):
                segment_url = urljoin(media_playlist.base_uri, segment.uri)
                
                # Yuklanish jarayonini foizda ko'rsatish
                progress = int(((i + 1) / total_segments) * 100)
                
                # Har 5%da xabarni yangilash (spam bo'lmasligi uchun)
                if progress % 5 == 0 and progress != last_reported_progress:
                    try:
                        await context.bot.edit_message_text(
                            chat_id=status_message.chat_id,
                            message_id=status_message.message_id,
                            text=f"Yuklanmoqda: [{i+1}/{total_segments}] - {progress:.2f}%"
                        )
                        last_reported_progress = progress
                    except Exception as e:
                        logger.warning(f"Xabarni yangilashda xatolik: {e}")

                segment_response = requests.get(segment_url, timeout=10)
                f.write(segment_response.content)

        return True, f"Yuklash yakunlandi! Fayl '{output_filename}' nomi bilan saqlandi."

    except requests.exceptions.RequestException as e:
        return False, f"\nXatolik: Tarmoqqa ulanib bo'lmadi yoki manzil noto'g'ri. {e}"
    except Exception as e:
        return False, f"\nKutilmagan xatolik yuz berdi: {e}"

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Foydalanuvchi /start buyrug'ini yuborganda javob qaytaradi."""
    await update.message.reply_html(
        "Salom! M3U8 formatidagi video manzilini (URL) yuboring, men uni yuklab beraman.\n\n"
        "<b>Misol:</b>\n"
        "<code>https://cph-p2p-msl.akamaized.net/hls/live/2000341/test/master.m3u8</code>"
    )

async def handle_m3u8_link(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Foydalanuvchi yuborgan M3U8 manzilini qayta ishlaydi."""
    m3u8_url = update.message.text
    
    # URL'ni oddiy tekshiruvdan o'tkazish
    if not m3u8_url.lower().startswith('http') or not m3u8_url.lower().endswith('.m3u8'):
        await update.message.reply_text("Iltimos, to'g'ri M3U8 manzilini yuboring. Manzil 'http' bilan boshlanib, '.m3u8' bilan tugashi kerak.")
        return

    status_message = await update.message.reply_text("Manzil qabul qilindi. Yuklashga tayyorgarlik...")

    # Fayl nomini yaratish
    try:
        path = urlparse(m3u8_url).path
        filename = os.path.basename(path)
        output_name = os.path.splitext(filename)[0] + ".ts"
        if not output_name or len(output_name) <= 3:
            output_name = f"video_{update.message.chat_id}.ts"
    except Exception:
        output_name = f"video_{update.message.chat_id}.ts"
    
    await context.bot.edit_message_text(chat_id=status_message.chat_id, message_id=status_message.message_id, text=f"Saqlanadigan fayl nomi: {output_name}")

    # Videoni yuklash
    success, message = await download_video(m3u8_url, output_name, status_message, context)

    if success:
        await context.bot.edit_message_text(chat_id=status_message.chat_id, message_id=status_message.message_id, text="Video yuklandi. Endi uni sizga yuboraman...")
        
        try:
            # Faylni yuborish
            with open(output_name, 'rb') as video_file:
                await context.bot.send_video(
                    chat_id=update.effective_chat.id,
                    video=video_file,
                    caption="Marhamat, yuklangan video!",
                    write_timeout=120, # Katta hajmdagi fayllar uchun vaqtni uzaytirish
                    connect_timeout=120
                )
            await context.bot.delete_message(chat_id=status_message.chat_id, message_id=status_message.message_id)
        except Exception as e:
            logger.error(f"Faylni yuborishda xatolik: {e}")
            await update.message.reply_text(f"Faylni yuborishda xatolik yuz berdi: {e}\nEhtimol, fayl hajmi Telegram chegarasidan (2 GB) kattadir.")
        finally:
            # Vaqtinchalik faylni o'chirib tashlash
            if os.path.exists(output_name):
                os.remove(output_name)
    else:
        # Xatolik haqida xabar yuborish
        await context.bot.edit_message_text(chat_id=status_message.chat_id, message_id=status_message.message_id, text=message)

def main() -> None:
    """Botni ishga tushirish."""
    application = Application.builder().token(TOKEN).build()

    # Buyruqlarni ro'yxatdan o'tkazish
    application.add_handler(CommandHandler("start", start))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_m3u8_link))

    # Botni ishga tushirish
    print("Bot ishga tushdi...")
    application.run_polling()

if __name__ == '__main__':
    keep_alive() # Veb-serverni ishga tushirish
    main()
