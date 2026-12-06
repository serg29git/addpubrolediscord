import os
import re
import json
import asyncio
import threading
from http.server import HTTPServer, BaseHTTPRequestHandler
import discord
from discord import app_commands
from discord.ext import commands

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

@bot.event
async def on_ready():
    print(f"Бот успешно запущен как {bot.user}")

@bot.command(name="sync")
async def sync_commands(ctx):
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

# --- UI Пикер для /multilangsetup ---
class MultiLangSetupView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=300)
        self.target_channel = None
        self.ru_channels = []
        self.en_channels = []

    @discord.ui.select(
        cls=discord.ui.ChannelSelect,
        placeholder="1. Выберите канал для сообщения с пикером",
        channel_types=[discord.ChannelType.text],
        min_values=1,
        max_values=1
    )
    async def select_target(self, interaction: discord.Interaction, select: discord.ui.ChannelSelect):
        self.target_channel = select.values[0]
        await interaction.response.defer()

    @discord.ui.select(
        cls=discord.ui.ChannelSelect,
        placeholder="2. Выберите каналы для РУССКИХ (можно несколько)",
        channel_types=[discord.ChannelType.text],
        min_values=1,
        max_values=25
    )
    async def select_ru(self, interaction: discord.Interaction, select: discord.ui.ChannelSelect):
        self.ru_channels = select.values
        await interaction.response.defer()

    @discord.ui.select(
        cls=discord.ui.ChannelSelect,
        placeholder="3. Выберите каналы для АНГЛИЙСКИХ (можно несколько)",
        channel_types=[discord.ChannelType.text],
        min_values=1,
        max_values=25
    )
    async def select_en(self, interaction: discord.Interaction, select: discord.ui.ChannelSelect):
        self.en_channels = select.values
        await interaction.response.defer()

    @discord.ui.button(label="Завершить и применить настройки", style=discord.ButtonStyle.success, emoji="✅")
    async def finish_setup(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.target_channel or not self.ru_channels or not self.en_channels:
            await interaction.response.send_message(
                "❌ Пожалуйста, выберите каналы во ВСЕХ трёх пунктах перед подтверждением!",
                ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True)
        guild = interaction.guild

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

        # Настраиваем доступы к каналам
        try:
            for ch in self.ru_channels:
                await ch.set_permissions(guild.default_role, view_channel=False)
                await ch.set_permissions(ru_role, view_channel=True)

            for ch in self.en_channels:
                await ch.set_permissions(guild.default_role, view_channel=False)
                await ch.set_permissions(en_role, view_channel=True)
        except discord.Forbidden:
            await interaction.followup.send("⚠️ Роли созданы, но у бота не хватило прав изменить видимость каналов! Поднимите роль бота выше в списке ролей.", ephemeral=True)

        embed = discord.Embed(
            title="🌐 Выбор языка / Language Selection",
            description=(
                "**Каналы с какими языками вы хотите видеть?**\n"
                "🇷🇺 — Нажмите, чтобы открыть русские каналы.\n\n"
                "**Which language channels do you want to see?**\n"
                "🇬🇧 — React to get access to English channels."
            ),
            color=discord.Color.gold()
        )
        msg = await self.target_channel.send(embed=embed)
        await msg.add_reaction("🇷🇺")
        await msg.add_reaction("🇬🇧")

        multilang_data[str(msg.id)] = {
            "ru_role_id": ru_role.id,
            "en_role_id": en_role.id
        }
        save_json(DATA_FILE, multilang_data)

        for child in self.children:
            child.disabled = True
        await interaction.edit_original_response(
            content=f"🎉 **Все готово!**\n- Сообщение отправлено в {self.target_channel.mention}\n- Роли `{ru_role_name}` и `{en_role_name}` созданы и настроены!",
            view=self
        )

@bot.tree.command(name="multilangsetup", description="Мастер быстрой настройки каналов по языкам с реакциями")
async def slash_multilangsetup(interaction: discord.Interaction):
    if not check_member_admin(interaction.user):
        await interaction.response.send_message("❌ У вас нет роли 'Права Администратора'!", ephemeral=True)
        return

    embed = discord.Embed(
        title="🛠 Настройка языковых каналов",
        description=(
            "1. Выберите канал, куда бот отправит сообщение с пикером.\n"
            "2. Выберите все русские каналы.\n"
            "3. Выберите все английские каналы.\n"
            "4. Нажмите зелёную кнопку для применения."
        ),
        color=discord.Color.blue()
    )
    await interaction.response.send_message(embed=embed, view=MultiLangSetupView(), ephemeral=True)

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

# --- Старые команды addpubrole ---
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
thor_id: int):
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
    print("ОШИБКА: Переменная DISCORD_TOKEN не найдена!")import os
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

# --- Фоновая задача: авто-синхронизация команд каждые 2 часа ---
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

# --- Слэш-команда /sync ---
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

# --- Текстовая команда !sync ---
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

# --- UI Пикер для /multilangsetup ---
class MultiLangSetupView(discord.ui.View):
    def __init__(self, current_channel: discord.TextChannel, guild_channels: list):
        super().__init__(timeout=300)
        self.current_channel = current_channel
        self.target_channel = current_channel  # По умолчанию выбран текущий канал
        self.ru_channels = []
        self.en_channels = []

        options = [
            discord.SelectOption(
                label=f"Текущий канал (#{current_channel.name})",
                value="current",
                description="Отправить сообщение прямо сюда",
                emoji="📍",
                default=True
            )
        ]
        
        for ch in guild_channels:
            if ch.id != current_channel.id and len(options) < 25:
                options.append(
                    discord.SelectOption(
                        label=f"#{ch.name}"[:100],
                        value=str(ch.id)
                    )
                )

        target_select = discord.ui.Select(
            placeholder="1. Куда отправить пикер (по умолчанию: текущий)",
            options=options,
            min_values=1,
            max_values=1
        )
        target_select.callback = self.select_target_callback
        self.add_item(target_select)

        ru_select = discord.ui.ChannelSelect(
            placeholder="2. Выберите каналы для РУССКИХ (можно несколько)",
            channel_types=[discord.ChannelType.text],
            min_values=1,
            max_values=25
        )
        ru_select.callback = self.select_ru_callback
        self.add_item(ru_select)

        en_select = discord.ui.ChannelSelect(
            placeholder="3. Выберите каналы для АНГЛИЙСКИХ (можно несколько)",
            channel_types=[discord.ChannelType.text],
            min_values=1,
            max_values=25
        )
        en_select.callback = self.select_en_callback
        self.add_item(en_select)

        finish_btn = discord.ui.Button(
            label="Завершить и применить настройки",
            style=discord.ButtonStyle.success,
            emoji="✅"
        )
        finish_btn.callback = self.finish_setup_callback
        self.add_item(finish_btn)

    async def select_target_callback(self, interaction: discord.Interaction):
        val = interaction.data["values"][0]
        if val == "current":
            self.target_channel = self.current_channel
        else:
            ch = interaction.guild.get_channel(int(val))
            if ch:
                self.target_channel = ch
        await interaction.response.defer()

    async def select_ru_callback(self, interaction: discord.Interaction):
        selected_ids = interaction.data["values"]
        self.ru_channels = [interaction.guild.get_channel(int(cid)) for cid in selected_ids if interaction.guild.get_channel(int(cid))]
        await interaction.response.defer()

    async def select_en_callback(self, interaction: discord.Interaction):
        selected_ids = interaction.data["values"]
        self.en_channels = [interaction.guild.get_channel(int(cid)) for cid in selected_ids if interaction.guild.get_channel(int(cid))]
        await interaction.response.defer()

    async def finish_setup_callback(self, interaction: discord.Interaction):
        if not self.target_channel or not self.ru_channels or not self.en_channels:
            await interaction.response.send_message(
                "❌ Пожалуйста, выберите каналы для РУССКИХ и АНГЛИЙСКИХ (пункты 2 и 3) перед подтверждением!",
                ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True)
        guild = interaction.guild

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

        # Настраиваем доступы к каналам
        try:
            for ch in self.ru_channels:
                await ch.set_permissions(guild.default_role, view_channel=False)
                await ch.set_permissions(ru_role, view_channel=True)

            for ch in self.en_channels:
                await ch.set_permissions(guild.default_role, view_channel=False)
                await ch.set_permissions(en_role, view_channel=True)
        except discord.Forbidden:
            await interaction.followup.send("⚠️ Роли созданы, но у бота не хватило прав изменить видимость каналов! Поднимите роль бота выше в списке ролей.", ephemeral=True)

        embed = discord.Embed(
            title="🌐 Выбор языка / Language Selection",
            description=(
                "**Каналы с какими языками вы хотите видеть?**\n"
                "🇷🇺 — Нажмите, чтобы открыть русские каналы.\n\n"
                "**Which language channels do you want to see?**\n"
                "🇬🇧 — React to get access to English channels."
            ),
            color=discord.Color.gold()
        )
        msg = await self.target_channel.send(embed=embed)
        await msg.add_reaction("🇷🇺")
        await msg.add_reaction("🇬🇧")

        multilang_data[str(msg.id)] = {
            "ru_role_id": ru_role.id,
            "en_role_id": en_role.id
        }
        save_json(DATA_FILE, multilang_data)

        for child in self.children:
            child.disabled = True
        await interaction.edit_original_response(
            content=f"🎉 **Все готово!**\n- Сообщение отправлено в {self.target_channel.mention}\n- Роли `{ru_role_name}` и `{en_role_name}` созданы и настроены!",
            view=self
        )

@bot.tree.command(name="multilangsetup", description="Мастер быстрой настройки каналов по языкам с реакциями")
async def slash_multilangsetup(interaction: discord.Interaction):
    if not check_member_admin(interaction.user):
        await interaction.response.send_message("❌ У вас нет роли 'Права Администратора'!", ephemeral=True)
        return

    text_channels = [ch for ch in interaction.guild.text_channels]
    view = MultiLangSetupView(interaction.channel, text_channels)

    embed = discord.Embed(
        title="🛠 Настройка языковых каналов",
        description=(
            "1. Выберите канал (по умолчанию стоит **Текущий канал** 📍).\n"
            "2. Выберите все русские каналы.\n"
            "3. Выберите все английские каналы.\n"
            "4. Нажмите зелёную кнопку для применения."
        ),
        color=discord.Color.blue()
    )
    await interaction.response.send_message(embed=embed, view=view, ephemeral=True)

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
