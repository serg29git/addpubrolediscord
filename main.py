import os
import re
import json
import asyncio
import threading
from http.server import HTTPServer, BaseHTTPRequestHandler
import discord
from discord import app_commands
from discord.ext import commands, tasks

# --- HTTP сервер для поддержания работы на бесплатных хостингах ---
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

# --- Настройки бота ---
intents = discord.Intents.default()
intents.message_content = True
intents.reactions = True
intents.guilds = True

bot = commands.Bot(command_prefix="!", intents=intents)

SETTINGS_FILE = "channel_settings.json"
DATA_FILE = "multilang_data.json"

def load_json(filename):
    if os.path.exists(filename):
        try:
            with open(filename, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}

def save_json(filename, data):
    try:
        with open(filename, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"Ошибка сохранения {filename}: {e}")

multilang_data = load_json(DATA_FILE)
role_messages = {}

def check_member_admin(member: discord.Member) -> bool:
    admin_role = discord.utils.get(member.roles, name="Права Администратора")
    is_server_admin = member.guild_permissions.administrator
    return bool(admin_role or is_server_admin)

def parse_channels_from_text(guild: discord.Guild, text: str):
    found_channels = []
    # 1. Поиск упоминаний каналов вида <#123456789>
    mention_ids = re.findall(r"<#(\d+)>", text)
    for cid in mention_ids:
        ch = guild.get_channel(int(cid))
        if ch and ch not in found_channels:
            found_channels.append(ch)

    # 2. Поиск по отдельным словам (ID или названия каналов)
    tokens = text.replace(",", " ").split()
    for token in tokens:
        clean_token = token.strip().lstrip("#").replace("<#", "").replace(">", "")
        if clean_token.isdigit():
            ch = guild.get_channel(int(clean_token))
            if ch and ch not in found_channels:
                found_channels.append(ch)
        else:
            ch = discord.utils.get(guild.text_channels, name=clean_token)
            if ch and ch not in found_channels:
                found_channels.append(ch)
    return found_channels

# --- Фоновая задача: авто-синхронизация каждые 2 часа ---
@tasks.loop(hours=2)
async def auto_sync_commands():
    try:
        print("⏳ [Авто-синхронизация] Синхронизация слэш-команд...")
        for guild in bot.guilds:
            bot.tree.copy_global_to(guild=guild)
            synced = await bot.tree.sync(guild=guild)
            print(f"✅ [Авто-синхронизация] Успешно синхронизировано {len(synced)} команд для сервера {guild.name}")
    except Exception as e:
        print(f"❌ [Авто-синхронизация] Ошибка: {e}")

@auto_sync_commands.before_loop
async def before_auto_sync():
    await bot.wait_until_ready()

@bot.event
async def on_ready():
    print(f"Бот успешно запущен как {bot.user}")
    if not auto_sync_commands.is_running():
        auto_sync_commands.start()

# --- Команды синхронизации ---
@bot.tree.command(name="sync", description="Синхронизировать слэш-команды на сервере")
async def slash_sync(interaction: discord.Interaction):
    if not check_member_admin(interaction.user):
        await interaction.response.send_message("❌ У вас нет роли 'Права Администратора'!", ephemeral=True)
        return

    await interaction.response.defer(ephemeral=True)
    try:
        bot.tree.copy_global_to(guild=interaction.guild)
        synced = await bot.tree.sync(guild=interaction.guild)
        await interaction.followup.send(f"✅ Успешно синхронизировано {len(synced)} слэш-команд!", ephemeral=True)
    except Exception as e:
        await interaction.followup.send(f"❌ Ошибка синхронизации: `{e}`", ephemeral=True)

@bot.command(name="sync")
async def text_sync(ctx):
    if not check_member_admin(ctx.author):
        await ctx.send("❌ У вас нет прав Администратора!")
        return

    msg = await ctx.send("⏳ Синхронизирую команды с сервером...")
    try:
        bot.tree.copy_global_to(guild=ctx.guild)
        synced = await bot.tree.sync(guild=ctx.guild)
        await msg.edit(content=f"✅ Успешно синхронизировано {len(synced)} слэш-команд!")
    except Exception as e:
        await msg.edit(content=f"❌ Ошибка синхронизации: `{e}`")

# --- Модальное окно мастера настройки /multilangsetup ---
class MultiLangSetupModal(discord.ui.Modal, title="🛠 Настройка языковых каналов"):
    target_input = discord.ui.TextInput(
        label="Канал для пикера (пусто = текущий канал)",
        placeholder="Оставьте пустым для текущего или укажите #канал",
        required=False,
        default=""
    )

    ru_input = discord.ui.TextInput(
        label="Каналы для РУССКИХ (любое количество)",
        placeholder="Укажите каналы через #: #чат #новости #мемы",
        style=discord.TextStyle.paragraph,
        required=True
    )

    en_input = discord.ui.TextInput(
        label="Каналы для АНГЛИЙСКИХ (любое количество)",
        placeholder="Укажите каналы через #: #general #news #memes",
        style=discord.TextStyle.paragraph,
        required=True
    )

    delete_old_input = discord.ui.TextInput(
        label="Удалять старое сообщение пикера?",
        placeholder="да / нет (по умолчанию: да)",
        required=False,
        default="да"
    )

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        guild = interaction.guild

        # 1. Определяем целевой канал
        target_text = self.target_input.value.strip()
        target_channel = interaction.channel
        if target_text and target_text.lower() not in ["current", "текущий"]:
            parsed = parse_channels_from_text(guild, target_text)
            if parsed:
                target_channel = parsed[0]

        # 2. Находим русские и английские каналы
        ru_channels = parse_channels_from_text(guild, self.ru_input.value)
        en_channels = parse_channels_from_text(guild, self.en_input.value)

        if not ru_channels or not en_channels:
            await interaction.followup.send(
                "❌ Не удалось распознать каналы! Убедитесь, что вы упомянули их через `#` (например, `#чат`).",
                ephemeral=True
            )
            return

        # 3. Удаление старого сообщения пикера (если включено)
        delete_old = self.delete_old_input.value.strip().lower() in ["да", "yes", "true", "1", "+", ""]
        if delete_old:
            # Ищем предыдущие сохранённые сообщения пикера на этом сервере
            to_delete = []
            for mid, info in list(multilang_data.items()):
                if info.get("guild_id") == guild.id or info.get("channel_id") == target_channel.id:
                    to_delete.append(mid)

            for mid in to_delete:
                try:
                    old_msg = await target_channel.fetch_message(int(mid))
                    await old_msg.delete()
                except Exception:
                    pass
                multilang_data.pop(mid, None)
            save_json(DATA_FILE, multilang_data)

        # 4. Создаем или находим роли
        ru_role_name = "russian channels / русские каналы"
        en_role_name = "english channels / английские каналы"

        ru_role = discord.utils.get(guild.roles, name=ru_role_name)
        if not ru_role:
            try:
                ru_role = await guild.create_role(name=ru_role_name, color=discord.Color.blue(), reason="Мульти-язык онбординг")
            except discord.Forbidden:
                await interaction.followup.send("❌ У бота нет прав управлять ролями!", ephemeral=True)
                return

        en_role = discord.utils.get(guild.roles, name=en_role_name)
        if not en_role:
            try:
                en_role = await guild.create_role(name=en_role_name, color=discord.Color.red(), reason="Мульти-язык онбординг")
            except discord.Forbidden:
                await interaction.followup.send("❌ У бота нет прав управлять ролями!", ephemeral=True)
                return

        # 5. Настраиваем доступы к каналам
        try:
            for ch in ru_channels:
                await ch.set_permissions(guild.default_role, view_channel=False)
                await ch.set_permissions(ru_role, view_channel=True)

            for ch in en_channels:
                await ch.set_permissions(guild.default_role, view_channel=False)
                await ch.set_permissions(en_role, view_channel=True)
        except discord.Forbidden:
            await interaction.followup.send(
                "⚠️ Роли созданы, но у бота не хватило прав изменить видимость каналов! Поднимите роль бота выше в списке ролей.",
                ephemeral=True
            )

        # 6. Отправляем красивый пикер
        embed = discord.Embed(
            title="🌐 Выбор языка / Language Selection",
            description=(
                "**Каналы с какими языками вы хотите видеть?**\n"
                "🇷🇺 — Нажмите на реакцию, чтобы открыть русские каналы.\n\n"
                "**Which language channels do you want to see?**\n"
                "🇬🇧 — React to get access to English channels."
            ),
            color=discord.Color.gold()
        )
        msg = await target_channel.send(embed=embed)
        await msg.add_reaction("🇷🇺")
        await msg.add_reaction("🇬🇧")

        # 7. Сохраняем информацию
        multilang_data[str(msg.id)] = {
            "guild_id": guild.id,
            "channel_id": target_channel.id,
            "ru_role_id": ru_role.id,
            "en_role_id": en_role.id
        }
        save_json(DATA_FILE, multilang_data)

        ru_mentions = ", ".join([ch.mention for ch in ru_channels])
        en_mentions = ", ".join([ch.mention for ch in en_channels])

        await interaction.followup.send(
            f"🎉 **Настройка завершена!**\n"
            f"- Пикер опубликован в: {target_channel.mention}\n"
            f"- Русские каналы ({len(ru_channels)}): {ru_mentions}\n"
            f"- Английские каналы ({len(en_channels)}): {en_mentions}\n"
            f"- Роли настроены и подключены к реакциям!",
            ephemeral=True
        )

@bot.tree.command(name="multilangsetup", description="Открыть форму настройки языковых каналов и реакций")
async def slash_multilangsetup(interaction: discord.Interaction):
    if not check_member_admin(interaction.user):
        await interaction.response.send_message("❌ У вас нет роли 'Права Администратора'!", ephemeral=True)
        return

    await interaction.response.send_modal(MultiLangSetupModal())

# --- Обработка реакций ---
@bot.event
async def on_raw_reaction_add(payload):
    if payload.user_id == bot.user.id:
        return

    msg_id = str(payload.message_id)

    if msg_id in multilang_data:
        guild = bot.get_guild(payload.guild_id)
        if not guild:
            return
        member = guild.get_member(payload.user_id)
        if not member:
            return

        emoji_str = str(payload.emoji)
        if emoji_str == "🇷🇺":
            role = guild.get_role(multilang_data[msg_id]["ru_role_id"])
            if role:
                await member.add_roles(role)
        elif emoji_str == "🇬🇧":
            role = guild.get_role(multilang_data[msg_id]["en_role_id"])
            if role:
                await member.add_roles(role)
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
    msg_id = str(payload.message_id)

    if msg_id in multilang_data:
        guild = bot.get_guild(payload.guild_id)
        if not guild:
            return
        member = guild.get_member(payload.user_id)
        if not member:
            return

        emoji_str = str(payload.emoji)
        if emoji_str == "🇷🇺":
            role = guild.get_role(multilang_data[msg_id]["ru_role_id"])
            if role:
                await member.remove_roles(role)
        elif emoji_str == "🇬🇧":
            role = guild.get_role(multilang_data[msg_id]["en_role_id"])
            if role:
                await member.remove_roles(role)
        return

    if payload.message_id in role_messages:
        data = role_messages[payload.message_id]
        if str(payload.emoji) == data["emoji"]:
            guild = bot.get_guild(payload.guild_id)
            role = guild.get_role(data["role_id"])
            member = guild.get_member(payload.user_id)
            if role and member:
                await member.remove_roles(role)

# --- Команды addpubrole ---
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
        await interaction.response.send_message("❌ У вас нет роли 'Права Администратора'!", ephemeral=True)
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
        await interaction.followup.send("❌ У бота нет прав управлять ролями!", ephemeral=True)
        return
    except Exception as e:
        await interaction.followup.send(f"❌ Ошибка: `{e}`", ephemeral=True)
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

async def resolve_target_channel_for_guild(guild: discord.Guild, sender_send_fn, author_id: int):
    settings = load_json(SETTINGS_FILE)
    saved_ch_id = settings.get(str(guild.id))
    if saved_ch_id:
        ch = guild.get_channel(saved_ch_id)
        if ch:
            return ch

    pattern = re.compile(r"публичн.*рол", re.IGNORECASE)
    matching_channels = [ch for ch in guild.text_channels if pattern.search(ch.name)]

    if not matching_channels:
        await sender_send_fn("❌ Канал со словами `публичные роли` в названии не найден!")
        return None

    chosen = matching_channels[0]
    settings[str(guild.id)] = chosen.id
    save_json(SETTINGS_FILE, settings)
    return chosen

token = os.environ.get("DISCORD_TOKEN")
if token:
    bot.run(token)
else:
    print("ОШИБКА: Переменная DISCORD_TOKEN не найдена!")
