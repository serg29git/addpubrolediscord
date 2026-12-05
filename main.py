import os
import re
import json
import asyncio
import threading
from http.server import HTTPServer, BaseHTTPRequestHandler
import discord
from discord import app_commands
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

# 2. Настройка бота
intents = discord.Intents.default()
intents.reactions = True
intents.guilds = True

bot = commands.Bot(command_prefix="!", intents=intents)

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
    try:
        synced = await bot.tree.sync()
        print(f"Синхронизировано {len(synced)} слэш-команд(ы)")
    except Exception as e:
        print(f"Ошибка синхронизации: {e}")
    print(f"Бот успешно запущен как {bot.user}")

def check_admin(interaction: discord.Interaction) -> bool:
    admin_role = discord.utils.get(interaction.user.roles, name="Права Администратора")
    is_server_admin = interaction.user.guild_permissions.administrator
    return bool(admin_role or is_server_admin)

async def resolve_target_channel(interaction: discord.Interaction):
    guild_id = str(interaction.guild_id)
    settings = load_settings()

    # 1. Если канал уже сохранён
    saved_ch_id = settings.get(guild_id)
    if saved_ch_id:
        ch = interaction.guild.get_channel(saved_ch_id)
        if ch:
            return ch

    # 2. Настоящий Regex Grep (grep -iE 'публичн.*рол')
    # Найдёт: '🐟 | публичные-роли', 'публичные роли', 'публичные_роли', 'role-публичные'
    pattern = re.compile(r"публичн.*рол", re.IGNORECASE)
    
    matching_channels = [
        ch for ch in interaction.guild.text_channels
        if pattern.search(ch.name)
    ]

    if not matching_channels:
        await interaction.followup.send("❌ Канал со словами `публичные роли` в названии не найден! Создайте его или настройте через `/setpubchannel`.")
        return None

    if len(matching_channels) == 1:
        chosen = matching_channels[0]
        settings[guild_id] = chosen.id
        save_settings(settings)
        return chosen

    # 3. Найдено несколько — интерактивный выбор
    number_emojis = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣"]
    candidates = matching_channels[:len(number_emojis)]

    lines = ["🔍 Найдено несколько похожих каналов. Выберите нужный (выбор сохранится):"]
    for idx, ch in enumerate(candidates):
        lines.append(f"{number_emojis[idx]} — {ch.mention} (`#{ch.name}`)")

    prompt_msg = await interaction.followup.send("\n".join(lines))
    for idx in range(len(candidates)):
        await prompt_msg.add_reaction(number_emojis[idx])

    def check(reaction, user):
        return (
            user.id == interaction.user.id
            and reaction.message.id == prompt_msg.id
            and str(reaction.emoji) in number_emojis[:len(candidates)]
        )

    try:
        reaction, _ = await bot.wait_for("reaction_add", timeout=30.0, check=check)
        chosen_idx = number_emojis.index(str(reaction.emoji))
        chosen = candidates[chosen_idx]
        settings[guild_id] = chosen.id
        save_settings(settings)
        await interaction.followup.send(f"✅ Выбран и сохранён канал: {chosen.mention}")
        return chosen
    except asyncio.TimeoutError:
        await interaction.followup.send("⏱ Время выбора канала истекло. Повторите команду.")
        return None

@bot.tree.command(name="addpubrole", description="Создать публичную роль по реакции")
@app_commands.describe(
    role_name="Название создаваемой роли",
    color="Цвет роли в формате HEX (#3498db)",
    emoji="Эмодзи для реакции (по умолчанию ✅)",
    to_pub_channel="Отправить в канал публичных ролей (True/False)"
)
async def addpubrole(
    interaction: discord.Interaction,
    role_name: str,
    color: str = "#3498db",
    emoji: str = "✅",
    to_pub_channel: bool = False
):
    if not check_admin(interaction):
        await interaction.response.send_message("❌ У вас нет роли **'Права Администратора'**!", ephemeral=True)
        return

    await interaction.response.defer()

    # Парсим HEX цвет
    clean_hex = color.replace("#", "")
    try:
        val = int(clean_hex, 16)
        if 0 <= val <= 0xFFFFFF:
            color_val = discord.Color(val)
        else:
            color_val = discord.Color.blue()
    except ValueError:
        color_val = discord.Color.blue()

    # Создаём роль
    try:
        new_role = await interaction.guild.create_role(
            name=role_name,
            color=color_val,
            reason=f"Создано через /addpubrole от {interaction.user}"
        )
    except discord.Forbidden:
        await interaction.followup.send("❌ У бота нет прав управлять ролями или его роль ниже создаваемой!")
        return
    except Exception as e:
        await interaction.followup.send(f"❌ Ошибка создания роли: `{e}`")
        return

    # Выбор канала
    target_channel = interaction.channel
    if to_pub_channel:
        target_channel = await resolve_target_channel(interaction)
        if not target_channel:
            return

    # Embed
    embed = discord.Embed(
        title="Reaction Roles",
        description=f"Роль **'{role_name}'** добавлена!\nRole **'{role_name}'** added!\n\nНажмите {emoji} чтобы получить роль.",
        color=color_val
    )
    embed.set_footer(text=f"ID роли: {new_role.id}")

    msg = await target_channel.send(embed=embed)
    try:
        await msg.add_reaction(emoji)
    except discord.HTTPException:
        emoji = "✅"
        await msg.add_reaction(emoji)

    role_messages[msg.id] = {
        "role_id": new_role.id,
        "emoji": emoji
    }

    if target_channel != interaction.channel:
        await interaction.followup.send(f"✅ Роль **'{role_name}'** создана и отправлена в {target_channel.mention}!")
    else:
        await interaction.followup.send(f"✅ Роль **'{role_name}'** успешно создана!")

@bot.tree.command(name="setpubchannel", description="Привязать конкретный канал для публичных ролей")
@app_commands.describe(channel="Выберите канал для публичных ролей")
async def setpubchannel(interaction: discord.Interaction, channel: discord.TextChannel):
    if not check_admin(interaction):
        await interaction.response.send_message("❌ У вас нет роли **'Права Администратора'**!", ephemeral=True)
        return

    settings = load_settings()
    settings[str(interaction.guild_id)] = channel.id
    save_settings(settings)
    await interaction.response.send_message(f"✅ Канал для публичных ролей установлен: {channel.mention}")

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
