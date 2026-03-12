import logging
import re
import requests
from bs4 import BeautifulSoup
from urllib.parse import urljoin
import time
import asyncio
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ConversationHandler, ContextTypes, CallbackQueryHandler

# ==================== CONFIGURATION ====================
TOKEN = "8741822855:AAGVuBgm197kD56_H8wAhwAoiqzolC0ed1U"
BASE_URL = "https://moviesda17.com/"
HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
}
AUTO_CLEAR_SECONDS = 30  # 30 வினாடிகளில் அழிக்கப்படும்

# Enable logging
logging.basicConfig(format='%(asctime)s - %(name)s - %(levelname)s - %(message)s', level=logging.DEBUG)
logger = logging.getLogger(__name__)

# Conversation states
MOVIE_NAME, MOVIE_YEAR, MOVIE_QUALITY = range(3)

# ==================== SCRAPING FUNCTIONS ====================
def extract_final_mp4(url):
    """download.moviespage.xyz போன்ற பக்கங்களில் இருந்து நேரடி mp4 இணைப்பைப் பிரித்தெடுக்கும்"""
    try:
        res = requests.get(url, headers=HEADERS, timeout=15)
        if ".mp4" in res.text:
            mp4_pattern = r'(https?://[^\s"\']+\.mp4)'
            matches = re.findall(mp4_pattern, res.text)
            if matches:
                return matches[0]
        soup = BeautifulSoup(res.text, 'html.parser')
        for a in soup.find_all('a', href=True):
            href = a['href']
            if ".mp4" in href or "uptoweb.link" in href:
                return href if href.startswith('http') else urljoin(url, href)
        for iframe in soup.find_all('iframe', src=True):
            src = iframe['src']
            if ".mp4" in src or "uptoweb.link" in src:
                return src if src.startswith('http') else urljoin(url, src)
        meta = soup.find('meta', attrs={'http-equiv': 'refresh'})
        if meta and meta.get('content'):
            content = meta['content']
            url_match = re.search(r'url=([^\s"\']+)', content, re.I)
            if url_match:
                redirect_url = url_match.group(1)
                full_redirect = redirect_url if redirect_url.startswith('http') else urljoin(url, redirect_url)
                return extract_final_mp4(full_redirect)
    except Exception as e:
        logger.error(f"mp4 பிரித்தெடுப்பதில் பிழை: {e}")
    return url

def get_total_pages(section_url):
    """கொடுக்கப்பட்ட பிரிவின் மொத்த பக்கங்களின் எண்ணிக்கையைக் கண்டுபிடிக்கும்"""
    try:
        res = requests.get(section_url, headers=HEADERS, timeout=10)
        soup = BeautifulSoup(res.text, 'html.parser')
        showing_text = soup.find(text=re.compile(r'Showing Page \d+ of \d+'))
        if showing_text:
            match = re.search(r'of (\d+)', showing_text)
            if match:
                return int(match.group(1))
        page_links = soup.find_all('a', href=re.compile(r'\?page=\d+'))
        if page_links:
            last_page = 1
            for link in page_links:
                match = re.search(r'page=(\d+)', link['href'])
                if match:
                    last_page = max(last_page, int(match.group(1)))
            return last_page
    except Exception as e:
        logger.error(f"get_total_pages பிழை: {e}")
    return 1

def get_final_link(movie_url, movie_keyword, quality):
    """படத்தின் பக்கத்தில் இருந்து இறுதி mp4 இணைப்பைப் பெறும்"""
    visited = set()
    def recursive_follow(url, depth=1):
        if depth > 15 or url in visited:
            return None
        visited.add(url)
        try:
            res = requests.get(url, headers=HEADERS, timeout=15)
            soup = BeautifulSoup(res.text, 'html.parser')
            # நேரடி MP4
            for a in soup.find_all('a', href=True):
                href = a['href']
                if ".mp4" in href or "uptoweb.link" in href:
                    if "sample" in href.lower() and quality and "sample" not in quality:
                        continue
                    return href if href.startswith('http') else urljoin(url, href)
            # downloadpage
            for a in soup.find_all('a', href=True):
                href = a['href']
                if "downloadpage" in href or "movies.downloadpage" in href or "download/page" in href:
                    full_url = urljoin(url, href)
                    mp4_link = extract_final_mp4(full_url)
                    if mp4_link:
                        return mp4_link
            # சாத்தியமான இணைப்புகளைச் சேகரி
            links = []
            for a in soup.find_all('a', href=True):
                text = a.text.lower().strip()
                href = a['href'].lower()
                if any(x in href for x in ["google", "telegram", "facebook", "twitter", "whatsapp", "javascript:"]):
                    continue
                full = urljoin(url, a['href'])
                if quality and quality in text:
                    return recursive_follow(full, depth+1)
                if any(x in text for x in ["server", "download", "page", "epi", "season", "episode"]):
                    links.append((text, full))
                elif movie_keyword in href or movie_keyword in text:
                    links.append((text, full))
            for txt, nxt in links:
                if nxt == url:
                    continue
                res_link = recursive_follow(nxt, depth+1)
                if res_link:
                    return res_link
                time.sleep(1)
        except Exception as e:
            logger.error(f"follow பிழை: {e}")
        return None
    return recursive_follow(movie_url, 1)

def search_movie_by_year(movie_name, year, quality):
    """குறிப்பிட்ட வருடப் பிரிவில் உள்ள எல்லாப் பக்கங்களிலும் படத்தைத் தேடும்"""
    movie_clean = movie_name.lower().strip()
    section_url = f"{BASE_URL}tamil-{year}-movies/"
    total_pages = get_total_pages(section_url)
    logger.info(f"மொத்த பக்கங்கள்: {total_pages}")
    for page in range(1, total_pages + 1):
        page_url = section_url if page == 1 else f"{section_url}?page={page}"
        try:
            logger.info(f"தேடுகிறேன்: {page_url}")
            res = requests.get(page_url, headers=HEADERS, timeout=10)
            soup = BeautifulSoup(res.text, 'html.parser')
            for a in soup.find_all('a', href=True):
                link_text = a.text.lower().strip()
                href = a['href'].lower()
                if movie_clean in link_text or movie_clean in href:
                    movie_url = urljoin(section_url, a['href'])
                    logger.info(f"படம் கிடைத்தது: {a.text.strip()}")
                    final_link = get_final_link(movie_url, movie_clean, quality)
                    if final_link and "downloadpage" in final_link:
                        final_link = extract_final_mp4(final_link)
                    return final_link
            time.sleep(1)
        except Exception as e:
            logger.error(f"பக்கம் {page} பிழை: {e}")
            continue
    return None

# ==================== AUTO CLEAR FUNCTION ====================
async def auto_clear_messages(context: ContextTypes.DEFAULT_TYPE, chat_id: int, message_ids: list):
    """30 வினாடிகள் கழித்து குறிப்பிட்ட messages-ஐ நீக்கும்"""
    await asyncio.sleep(AUTO_CLEAR_SECONDS)
    for msg_id in message_ids:
        try:
            await context.bot.delete_message(chat_id=chat_id, message_id=msg_id)
            logger.info(f"Message {msg_id} deleted after {AUTO_CLEAR_SECONDS} seconds")
        except Exception as e:
            logger.error(f"Failed to delete message {msg_id}: {e}")

# ==================== TELEGRAM HANDLERS ====================
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    keyboard = [
        [InlineKeyboardButton("🎬 புதிய தேடல்", callback_data='new_search')],
        [InlineKeyboardButton("❓ உதவி", callback_data='help')]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    sent_msg = await update.message.reply_text(
        "👋 வணக்கம்! நான் Moviesda தளத்தில் படங்களைத் தேடி டவுன்லோட் இணைப்பு தரும் பைத்தான் பயிலகம்.\n\n"
        "கீழே உள்ள பொத்தானை அழுத்தி தொடங்கவும்.\n\n"
        f"⏱️ தேடல் முடிந்த {AUTO_CLEAR_SECONDS} வினாடிகளில் இந்த உரையாடல் தானாக அழிக்கப்படும்.",
        reply_markup=reply_markup
    )
    
    # Start message-ஐயும் auto-clear பட்டியலில் சேர்க்க
    if 'clear_messages' not in context.chat_data:
        context.chat_data['clear_messages'] = []
    context.chat_data['clear_messages'].append(sent_msg.message_id)
    
    return ConversationHandler.END

async def button_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    
    if query.data == 'new_search':
        sent_msg = await query.edit_message_text(text="எந்த படம் வேண்டும்? (பெயரை மட்டும் தாருங்கள்)")
        # இந்த message-ஐயும் clear பட்டியலில் சேர்க்க
        if 'clear_messages' not in context.chat_data:
            context.chat_data['clear_messages'] = []
        context.chat_data['clear_messages'].append(sent_msg.message_id)
        return MOVIE_NAME
    elif query.data == 'help':
        keyboard = [[InlineKeyboardButton("🎬 புதிய தேடல்", callback_data='new_search')]]
        reply_markup = InlineKeyboardMarkup(keyboard)
        sent_msg = await query.edit_message_text(
            text="❓ **உதவி**\n\n"
                 "1. /start அழுத்தி தொடங்கவும்\n"
                 "2. படத்தின் பெயரை உள்ளிடவும்\n"
                 "3. வருடத்தை உள்ளிடவும்\n"
                 "4. தரத்தை உள்ளிடவும் (விருப்பம்)\n\n"
                 "நான் தானாகத் தேடி நேரடி `.mp4` இணைப்பைத் தருவேன்.\n\n"
                 "**உதாரணம்:** Papanasam, 2015, 720p",
            reply_markup=reply_markup
        )
        # Help message-ஐயும் clear பட்டியலில் சேர்க்க
        if 'clear_messages' not in context.chat_data:
            context.chat_data['clear_messages'] = []
        context.chat_data['clear_messages'].append(sent_msg.message_id)
        return ConversationHandler.END

async def get_movie_name(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data['movie_name'] = update.message.text.strip()
    logger.info(f"படத்தின் பெயர்: {context.user_data['movie_name']}")
    sent_msg = await update.message.reply_text("எந்த வருடம்? (எ.கா., 2015)")
    
    # User message மற்றும் bot reply இரண்டையும் clear பட்டியலில் சேர்க்க
    if 'clear_messages' not in context.chat_data:
        context.chat_data['clear_messages'] = []
    context.chat_data['clear_messages'].append(update.message.message_id)
    context.chat_data['clear_messages'].append(sent_msg.message_id)
    
    return MOVIE_YEAR

async def get_movie_year(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    year = update.message.text.strip()
    if not year.isdigit() or len(year) != 4:
        error_msg = await update.message.reply_text("❌ சரியான வருடத்தை உள்ளிடுங்கள் (எ.கா., 2015). மீண்டும் முயற்சிக்கவும்:")
        context.chat_data['clear_messages'].append(update.message.message_id)
        context.chat_data['clear_messages'].append(error_msg.message_id)
        return MOVIE_YEAR
    
    context.user_data['year'] = year
    logger.info(f"வருடம்: {year}")
    sent_msg = await update.message.reply_text("குவாலிட்டி வேண்டுமா? (480p/720p/1080p) இல்லை என்றால் 'இல்லை' அல்லது Enter அழுத்தவும்:")
    
    context.chat_data['clear_messages'].append(update.message.message_id)
    context.chat_data['clear_messages'].append(sent_msg.message_id)
    
    return MOVIE_QUALITY

async def get_movie_quality(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    qual = update.message.text.strip().lower()
    if qual in ['இல்லை', 'no', '']:
        qual = ''
    context.user_data['quality'] = qual
    movie = context.user_data['movie_name']
    year = context.user_data['year']
    
    logger.info(f"தேடல் தொடங்குகிறது: {movie}, {year}, {qual}")
    
    # User message-ஐ clear பட்டியலில் சேர்க்க
    context.chat_data['clear_messages'].append(update.message.message_id)
    
    # Waiting message
    wait_msg = await update.message.reply_text(f"🔍 '{movie}' படத்தை {year}-ல் தேடுகிறேன்... (சிறிது நேரம் ஆகலாம்)")
    context.chat_data['clear_messages'].append(wait_msg.message_id)

    try:
        # தேடலைப் பின்னணியில் இயக்கு
        link = await asyncio.to_thread(search_movie_by_year, movie, year, qual)
        
        await wait_msg.delete()
        context.chat_data['clear_messages'].remove(wait_msg.message_id)  # ஏற்கனவே நீக்கப்பட்டதால் பட்டியலில் இருந்து நீக்கு
        
        if link:
            if ".mp4" in link or "uptoweb.link" in link or "biggshare" in link or "download.php" in link:
                result_msg = await update.message.reply_text(
                    f"✅ **நேரடி டவுன்லோட் இணைப்பு கிடைத்தது!**\n\n"
                    f"🔗 **படத்தின் பெயர்:** {movie}\n"
                    f"📅 **வருடம்:** {year}\n"
                    f"⚙️ **தரம்:** {qual if qual else 'குறிப்பிடப்படவில்லை'}\n\n"
                    f"📥 **இணைப்பை நகலெடுக்க கீழே தட்டவும்:**\n\n"
                    f"`{link}`\n\n"
                    f"👉 இந்த இணைப்பை உங்கள் பிரவுசரில் திறந்தால் நேரடியாக டவுன்லோட் தொடங்கும்.\n\n"
                    f"⏱️ இந்த செய்தி {AUTO_CLEAR_SECONDS} வினாடிகளில் அழிக்கப்படும்."
                )
                context.chat_data['clear_messages'].append(result_msg.message_id)
            else:
                result_msg = await update.message.reply_text(f"⚠️ இணைப்பு கிடைத்தது:\n\n`{link}`")
                context.chat_data['clear_messages'].append(result_msg.message_id)
        else:
            result_msg = await update.message.reply_text(f"❌ '{movie}' படம் {year}-ல் கிடைக்கவில்லை. வேறு வருடத்தில் முயற்சிக்கவும்.")
            context.chat_data['clear_messages'].append(result_msg.message_id)
    except Exception as e:
        error_msg = await update.message.reply_text(f"❌ தேடலில் பிழை: {str(e)}")
        context.chat_data['clear_messages'].append(error_msg.message_id)
        logger.error(f"தேடல் பிழை: {e}", exc_info=True)

    # மீண்டும் தேட ஒரு button
    keyboard = [[InlineKeyboardButton("🔍 மீண்டும் தேட", callback_data='new_search')]]
    reply_markup = InlineKeyboardMarkup(keyboard)
    button_msg = await update.message.reply_text("வேறு படம் தேட வேண்டுமா?", reply_markup=reply_markup)
    context.chat_data['clear_messages'].append(button_msg.message_id)

    # Auto-clear task-ஐ தொடங்கு
    asyncio.create_task(auto_clear_messages(context, update.effective_chat.id, context.chat_data['clear_messages']))

    return ConversationHandler.END

async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    await update.message.reply_text("தேடல் ரத்து செய்யப்பட்டது. /start மூலம் மீண்டும் தொடங்கவும்.")
    return ConversationHandler.END

async def error_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Log the error and send a message to the user."""
    logger.error(msg="Exception while handling an update:", exc_info=context.error)
    try:
        if update and update.effective_message:
            await update.effective_message.reply_text("ஒரு பிழை ஏற்பட்டது. மீண்டும் /start மூலம் தொடங்கவும்.")
    except:
        pass

# ==================== MAIN ====================
def main() -> None:
    app = Application.builder().token(TOKEN).build()

    conv_handler = ConversationHandler(
        entry_points=[
            CallbackQueryHandler(button_callback, pattern='^new_search$'),
            CommandHandler('start', start)  # /start-ஐயும் entry point ஆக்கு
        ],
        states={
            MOVIE_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, get_movie_name)],
            MOVIE_YEAR: [MessageHandler(filters.TEXT & ~filters.COMMAND, get_movie_year)],
            MOVIE_QUALITY: [MessageHandler(filters.TEXT & ~filters.COMMAND, get_movie_quality)],
        },
        fallbacks=[CommandHandler('cancel', cancel)],
    )

    app.add_handler(conv_handler)
    app.add_error_handler(error_handler)

    print("🤖 Bot started. Press Ctrl+C to stop.")
    print(f"⏱️ Auto-clear feature enabled: Messages will be deleted after {AUTO_CLEAR_SECONDS} seconds.")
    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == '__main__':
    main()
