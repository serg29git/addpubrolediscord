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
intents.message_content = True
intents.reactions = True
intents.guilds = True

class MyBot(commands.Bot):
    def __init__(self):
        super().__init__(command_prefix="!", intents=intents)

    async def setup_hook(self):
        # Регистрация слэш команд при старте
        pass

bot = MyBot()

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

def check_member_admin(member: discord.Member) -> bool:
    admin_role = discord.utils.get(member.roles, name="Права Администратора")
    is_server_admin = member.guild_permissions.administrator
    return bool(admin_role or is_server_admin)

# ==================== КОМАНДА ДЛЯ РУЧНОЙ СИНХРОНИЗАЦИИ ====================
@bot.command(name="sync")
async def sync_commands(ctx):
    """Синхронизирует слэш-команды прямо на текущий сервер мгновенно"""
    if not check_member_admin(ctx.author):
        await ctx.send("❌ У вас нет прав Администратора!")
        return

    msg = await ctx.send("⏳ Синхронизирую слэш-команды с сервером...")
    try:
        bot.tree.copy_global_to(guild=ctx.guild)
        synced = await bot.tree.sync(guild=ctx.guild)
        await msg.edit(content=f"✅ Успешно синхронизировано {len(synced)} слэш-команд для этого сервера! Перезайди в канал или нажми `/`.")
    except Exception as e:
        await msg.edit(content=f"❌ Ошибка синхронизации: `{e}`")

async def resolve_target_channel_for_guild(guild: discord.Guild, sender_send_fn, author_id: int):
    guild_id = str(guild.id)
    settings = load_settings()

    saved_ch_id = settings.get(guild_id)
    if saved_ch_id:
        ch = guild.get_channel(saved_ch_id)
        if ch:
            return ch

    pattern = re.compile(r"публичн.*рол", re.IGNORECASE)
    matching_channels = [
        ch for ch in guild.text_channels
        if pattern.search(ch.name)
    ]

    if not matching_channels:
        await sender_send_fn("❌ Канал со словами `публичные роли` в названии не найден! Создайте его.")
        return None

    if len(matching_channels) == 1:
        chosen = matching_channels[0]
        settings[guild_id] = chosen.id
        save_settings(settings)
        return chosen

    number_emojis = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣"]
    candidates = matching_channels[:len(number_emojis)]

    lines = ["🔍 Найдено несколько похожих каналов. Выберите нужный:"]
    for idx, ch in enumerate(candidates):
        lines.append(f"{number_emojis[idx]} — {ch.mention} (`#{ch.name}`)")

    prompt_msg = await sender_send_fn("\n".join(lines))
    for idx in range(len(candidates)):
        await prompt_msg.add_reaction(number_emojis[idx])

    def check(reaction, user):
        return (
            user.id == author_id
            and reaction.message.id == prompt_msg.id
            and str(reaction.emoji) in number_emojis[:len(candidates)]
        )

    try:
        reaction, _ = await bot.wait_for("reaction_add", timeout=30.0, check=check)
        chosen_idx = number_emojis.index(str(reaction.emoji))
        chosen = candidates[chosen_idx]
        settings[guild_id] = chosen.id
        save_settings(settings)
        await sender_send_fn(f"✅ Выбран и сохранён канал: {chosen.mention}")
        return chosen
    except asyncio.TimeoutError:
        await sender_send_fn("⏱ Время выбора канала истекло. Повторите команду.")
        return None

# ==================== SLASH КОМАНДЫ (/) ====================

@bot.tree.command(name="addpubrole", description="Создать публичную роль по реакции")
@app_commands.describe(
    role_name="Название создаваемой роли",
    color="Цвет в HEX (например #3498db)",
    emoji="Эмодзи для реакции (по умолчанию ✅)",
    to_pub_channel="Отправить в канал публичных ролей"
)
async def slash_addpubrole(
    interaction: discord.Interaction,
    role_name: str,
    color: str = "#3498db",
    emoji: str = "✅",
    to_pub_channel: bool = False
):
    if not check_member_admin(interaction.user):
        await interaction.response.send_message("❌ У вас нет роли **'Права Администратора'**!", ephemeral=True)
        return

    await interaction.response.defer()

    clean_hex = color.replace("#", "")
    try:
        val = int(clean_hex, 16)
        color_val = discord.Color(val) if 0 <= val <= 0xFFFFFF else discord.Color.blue()
    except ValueError:
        color_val = discord.Color.blue()

    try:
        new_role = await interaction.guild.create_role(
            name=role_name,
            color=color_val,
            reason=f"Создано через /addpubrole от {interaction.user}"
        )
    except discord.Forbidden:
        await interaction.followup.send("❌ У бота нет прав управлять ролями!")
        return
    except Exception as e:
        await interaction.followup.send(f"❌ Ошибка создания роли: `{e}`")
        return

    target_channel = interaction.channel
    if to_pub_channel:
        target_channel = await resolve_target_channel_for_guild(
            interaction.guild,
            interaction.followup.send,
            interaction.user.id
        )
        if not target_channel:
            return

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

    role_messages[msg.id] = {"role_id": new_role.id, "emoji": emoji}

    if target_channel != interaction.channel:
        await interaction.followup.send(f"✅ Роль **'{role_name}'** создана и отправлена в {target_channel.mention}!")
    else:
        await interaction.followup.send(f"✅ Роль **'{role_name}'** создана!")

@bot.tree.command(name="setpubchannel", description="Привязать конкретный канал для публичных ролей")
@app_commands.describe(channel="Выберите канал для публичных ролей")
async def slash_setpubchannel(interaction: discord.Interaction, channel: discord.TextChannel):
    if not check_member_admin(interaction.user):
        await interaction.response.send_message("❌ У вас нет роли **'Права Администратора'**!", ephemeral=True)
        return

    settings = load_settings()
    settings[str(interaction.guild_id)] = channel.id
    save_settings(settings)
    await interaction.response.send_message(f"✅ Канал для публичных ролей установлен: {channel.mention}")

# ==================== ОБЫЧНЫЕ ТЕКСТОВЫЕ КОМАНДЫ (!) ====================

@bot.command(name="addpubrole")
async def text_addpubrole(ctx, *, raw_args: str = None):
    if not raw_args:
        await ctx.send("❌ Пример:\n`!addpubrole рыба #00ff00 -e 🐟 -c`")
        return

    if not check_member_admin(ctx.author):
        await ctx.send("❌ У вас нет роли **'Права Администратора'**!")
        return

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
                await ctx.send("❌ Укажите эмодзи после `-e`!")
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

    target_channel = ctx.channel
    if use_channel:
        target_channel = await resolve_target_channel_for_guild(ctx.guild, ctx.send, ctx.author.id)
        if not target_channel:
            return

    try:
        new_role = await ctx.guild.create_role(
            name=role_name, 
            color=color_val, 
            reason=f"Создано через addpubrole от {ctx.author}"
        )
    except discord.Forbidden:
        await ctx.send("❌ У бота нет прав управлять ролями!")
        return
    except Exception as e:
        await ctx.send(f"❌ Ошибка создания роли: `{e}`")
        return

    embed = discord.Embed(
        title="Reaction Roles",
        description=f"Роль **'{role_name}'** добавлена!\nRole **'{role_name}'** added!\n\nНажмите {reaction_emoji} чтобы получить роль.",
        color=color_val
    )
    embed.set_footer(text=f"ID роли: {new_role.id}")

    msg = await target_channel.send(embed=embed)
    try:
        await msg.add_reaction(reaction_emoji)
    except discord.HTTPException:
        reaction_emoji = "✅"
        await msg.add_reaction(reaction_emoji)

    role_messages[msg.id] = {"role_id": new_role.id, "emoji": reaction_emoji}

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
