import os
import re
import json
import asyncio
import os
import re
import json
import asyncio
import threading
from http.server import HTTPServer, BaseHTTPRequestHandler
import discord
from discord.ext import commands

# 1. Сервер-заглушка для стабильности хостинга
class SimpleHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"Bot is alive!")

def run_http_server():
    port = int(os.environ.get("PORT", 8080))
    server = HTTPServer(("0.0.0.0", port), SimpleHandler)
    server.serve_forever()

threading.Thread(target=run_http_server, daemon=True).start()

# 2. Настройка бота: префиксы и '!' и '/'
intents = discord.Intents.default()
intents.message_content = True
intents.reactions = True
intents.guilds = True

bot = commands.Bot(command_prefix=["!", "/"], intents=intents)

SETTINGS_FILE = "channel_settings.json"

def load_settings():
    if os.path.exists(SETTINGS_FILE):
        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}

def save_settings(settings):
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(settings, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"Ошибка сохранения настроек: {e}")

# Хранилище связок: {id_сообщения: {"role_id": int, "emoji": str}}
role_messages = {}

@bot.event
async def on_ready():
    print(f"Бот успешно запущен как {bot.user}")

async def resolve_target_channel(ctx):
    guild_id = str(ctx.guild.id)
    settings = load_settings()

    # 1. Если для сервера уже сохранён конкретный канал
    saved_ch_id = settings.get(guild_id)
    if saved_ch_id:
        ch = ctx.guild.get_channel(saved_ch_id)
        if ch:
            return ch

    # 2. Regex Grep: найдёт '🐟 | публичные-роли', 'публичные роли', 'публичные_роли'
    pattern = re.compile(r"публичн.*рол", re.IGNORECASE)
    matching_channels = [
        ch for ch in ctx.guild.text_channels
        if pattern.search(ch.name)
    ]

    if not matching_channels:
        await ctx.send("❌ Канал с `публичные роли` в названии не найден! Создайте его.")
        return None

    if len(matching_channels) == 1:
        chosen = matching_channels[0]
        settings[guild_id] = chosen.id
        save_settings(settings)
        return chosen

    # 3. Найдено несколько совпадений — интерактивный выбор
    number_emojis = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣"]
    candidates = matching_channels[:len(number_emojis)]

    lines = ["🔍 Найдено несколько похожих каналов. Выберите нужный (выбор сохранится):"]
    for idx, ch in enumerate(candidates):
        lines.append(f"{number_emojis[idx]} — {ch.mention} (`#{ch.name}`)")

    prompt_msg = await ctx.send("\n".join(lines))
    for idx in range(len(candidates)):
        await prompt_msg.add_reaction(number_emojis[idx])

    def check(reaction, user):
        return (
            user.id == ctx.author.id
            and reaction.message.id == prompt_msg.id
            and str(reaction.emoji) in number_emojis[:len(candidates)]
        )

    try:
        reaction, _ = await bot.wait_for("reaction_add", timeout=30.0, check=check)
        chosen_idx = number_emojis.index(str(reaction.emoji))
        chosen = candidates[chosen_idx]
        settings[guild_id] = chosen.id
        save_settings(settings)
        await ctx.send(f"✅ Выбран и сохранён канал: {chosen.mention}")
        return chosen
    except asyncio.TimeoutError:
        await ctx.send("⏱ Время выбора канала истекло. Повторите команду.")
        return None

@bot.command(name="setpubchannel")
async def setpubchannel(ctx, channel: discord.TextChannel = None):
    admin_role = discord.utils.get(ctx.author.roles, name="Права Администратора")
    is_server_admin = ctx.author.guild_permissions.administrator

    if not admin_role and not is_server_admin:
        await ctx.send("❌ У вас нет роли **'Права Администратора'**!")
        return

    target = channel or ctx.channel
    settings = load_settings()
    settings[str(ctx.guild.id)] = target.id
    save_settings(settings)
    await ctx.send(f"✅ Канал для публичных ролей установлен: {target.mention}")

@bot.command(name="addpubrole")
async def addpubrole(ctx, *, raw_args: str = None):
    # 0. Проверка аргументов
    if not raw_args:
        await ctx.send("❌ Пример использования:\n`/addpubrole абоба #ffffff -c`\n`/addpubrole крутая рыба -e 🐟 --channel`")
        return

    # 1. Проверка роли "Права Администратора"
    admin_role = discord.utils.get(ctx.author.roles, name="Права Администратора")
    is_server_admin = ctx.author.guild_permissions.administrator

    if not admin_role and not is_server_admin:
        await ctx.send("❌ У вас нет роли **'Права Администратора'** для создания ролей!")
        return

    # 2. Разбираем строку аргументов
    tokens = raw_args.split()
    use_channel = False
    reaction_emoji = "✅"
    color_val = discord.Color.blue()
    name_parts = []

    i = 0
    while i < len(tokens):
        token = tokens[i]
        if token in ["-c", "--channel"]:
            use_channel = True
            i += 1
        elif token in ["-e", "--emoji"]:
            if i + 1 < len(tokens):
                reaction_emoji = tokens[i + 1]
                i += 2
            else:
                await ctx.send("❌ Вы указали флаг `-e`, но не указали эмодзи! Пример: `-e 🐟`")
                return
        elif token.startswith("#") or (len(token) == 6 and all(c in "0123456789abcdefABCDEF" for c in token)):
            clean_hex = token.replace("#", "")
            try:
                val = int(clean_hex, 16)
                if 0 <= val <= 0xFFFFFF:
                    color_val = discord.Color(val)
            except ValueError:
                pass
            i += 1
        else:
            name_parts.append(token)
            i += 1

    role_name = " ".join(name_parts).strip()
    if not role_name:
        await ctx.send("❌ Укажите название роли!")
        return

    # Определение целевого канала (grep)
    target_channel = ctx.channel
    if use_channel:
        target_channel = await resolve_target_channel(ctx)
        if not target_channel:
            return

    # 3. Создаем роль на сервере
    try:
        new_role = await ctx.guild.create_role(
            name=role_name, 
            color=color_val, 
            reason=f"Создано через addpubrole от {ctx.author}"
        )
    except discord.Forbidden:
        await ctx.send("❌ У бота нет прав управлять ролями или его роль ниже создаваемой!")
        return
    except Exception as e:
        await ctx.send(f"❌ Ошибка создания роли: `{e}`")
        return

    # 4. Делаем Embed
    embed = discord.Embed(
        title="Reaction Roles",
        description=f"Роль **'{role_name}'** добавлена!\nRole **'{role_name}'** added!\n\nНажмите {reaction_emoji} чтобы получить роль.",
        color=color_val
    )
    embed.set_footer(text=f"ID роли: {new_role.id}")

    # 5. Отправляем в целевой канал и ставим реакцию
    msg = await target_channel.send(embed=embed)
    try:
        await msg.add_reaction(reaction_emoji)
    except discord.HTTPException:
        await ctx.send(f"⚠️ Не удалось поставить реакцию `{reaction_emoji}`. Установлена ✅.")
        reaction_emoji = "✅"
        await msg.add_reaction(reaction_emoji)

    role_messages[msg.id] = {
        "role_id": new_role.id,
        "emoji": reaction_emoji
    }

    if target_channel != ctx.channel:
        await ctx.send(f"✅ Роль **'{role_name}'** создана и отправлена в {target_channel.mention}!")

@bot.event
async def on_raw_reaction_add(payload):
    if payload.user_id == bot.user.id:
        return
    if payload.message_id in role_messages:
        data = role_messages[payload.message_id]
        if str(payload.emoji) == data["emoji"]:
            guild = bot.get_guild(payload.guild_id)
            role = guild.get_role(data["role_id"])
            member = guild.get_member(payload.user_id)
            if role and member:
                await member.add_roles(role)

@bot.event
async def on_raw_reaction_remove(payload):
    if payload.message_id in role_messages:
        data = role_messages[payload.message_id]
        if str(payload.emoji) == data["emoji"]:
            guild = bot.get_guild(payload.guild_id)
            role = guild.get_role(data["role_id"])
            member = guild.get_member(payload.user_id)
            if role and member:
                await member.remove_roles(role)

token = os.environ.get("DISCORD_TOKEN")
if token:
    bot.run(token)
else:
    print("ОШИБКА: Переменная DISCORD_TOKEN не найдена!")
