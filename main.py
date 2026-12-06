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

# --- Интерактивный UI-интерфейс /multilangsetup без лимитов каналов ---
class MultiLangSetupView(discord.ui.View):
    def __init__(self, admin: discord.Member, current_channel: discord.TextChannel, notice_msg: discord.Message = None):
        super().__init__(timeout=600)
        self.admin = admin
        self.notice_msg = notice_msg
        self.target_channel = current_channel
        self.ru_channels = []
        self.en_channels = []
        self.delete_old = True

        allowed_types = [
            discord.ChannelType.text,
            discord.ChannelType.voice
        ]

        # 1. Селектор канала для пикера
        self.target_select = discord.ui.ChannelSelect(
            placeholder=f"📍 Куда отправить (по умолчанию: #{current_channel.name})",
            channel_types=[discord.ChannelType.text],
            min_values=1,
            max_values=1,
            row=0
        )
        self.target_select.callback = self.target_select_callback
        self.add_item(self.target_select)

        # 2. Селектор каналов для русских (накопительный)
        self.ru_select = discord.ui.ChannelSelect(
            placeholder="🇷🇺 Добавить РУССКИЕ каналы (можно выбирать пачками)",
            channel_types=allowed_types,
            min_values=1,
            max_values=25,
            row=1
        )
        self.ru_select.callback = self.ru_select_callback
        self.add_item(self.ru_select)

        # 3. Селектор каналов для английских (накопительный)
        self.en_select = discord.ui.ChannelSelect(
            placeholder="🇬🇧 Добавить АНГЛИЙСКИЕ каналы (можно выбирать пачками)",
            channel_types=allowed_types,
            min_values=1,
            max_values=25,
            row=2
        )
        self.en_select.callback = self.en_select_callback
        self.add_item(self.en_select)

        # 4. Переключатель удаления старого сообщения
        self.toggle_delete_btn = discord.ui.Button(
            label="Удалять старое: ДА",
            style=discord.ButtonStyle.secondary,
            emoji="🗑️",
            row=3
        )
        self.toggle_delete_btn.callback = self.toggle_delete_callback
        self.add_item(self.toggle_delete_btn)

        # Кнопка сброса выбранных каналов
        self.reset_btn = discord.ui.Button(
            label="Сбросить выбор",
            style=discord.ButtonStyle.danger,
            emoji="🔄",
            row=3
        )
        self.reset_btn.callback = self.reset_callback
        self.add_item(self.reset_btn)

        # 5. Кнопка подтверждения и применения
        self.finish_btn = discord.ui.Button(
            label="Применить и создать пикер",
            style=discord.ButtonStyle.success,
            emoji="✅",
            row=4
        )
        self.finish_btn.callback = self.finish_callback
        self.add_item(self.finish_btn)

    def get_summary_embed(self):
        ru_text = ", ".join([ch.mention for ch in self.ru_channels]) if self.ru_channels else "*пока не выбрано*"
        en_text = ", ".join([ch.mention for ch in self.en_channels]) if self.en_channels else "*пока не выбрано*"
        
        embed = discord.Embed(
            title="🛠 Настройка языковых каналов (без лимитов)",
            description=(
                f"**📍 Канал отправки:** {self.target_channel.mention}\n"
                f"**🗑 Удалять старое:** {'Да' if self.delete_old else 'Нет'}\n\n"
                f"**🇷🇺 Русские каналы ({len(self.ru_channels)}):**\n{ru_text}\n\n"
                f"**🇬🇧 Английские каналы ({len(self.en_channels)}):**\n{en_text}\n\n"
                "💡 *Подсказка: Каналы можно выбирать несколько раз подряд — они суммируются без лимита в 25 каналов!*"
            ),
            color=discord.Color.blue()
        )
        return embed

    async def target_select_callback(self, interaction: discord.Interaction):
        self.target_channel = self.target_select.values[0]
        await interaction.response.edit_message(embed=self.get_summary_embed(), view=self)

    async def ru_select_callback(self, interaction: discord.Interaction):
        # Накопительное добавление без дубликатов
        for ch in self.ru_select.values:
            if ch not in self.ru_channels:
                self.ru_channels.append(ch)
        await interaction.response.edit_message(embed=self.get_summary_embed(), view=self)

    async def en_select_callback(self, interaction: discord.Interaction):
        # Накопительное добавление без дубликатов
        for ch in self.en_select.values:
            if ch not in self.en_channels:
                self.en_channels.append(ch)
        await interaction.response.edit_message(embed=self.get_summary_embed(), view=self)

    async def toggle_delete_callback(self, interaction: discord.Interaction):
        self.delete_old = not self.delete_old
        if self.delete_old:
            self.toggle_delete_btn.label = "Удалять старое: ДА"
            self.toggle_delete_btn.style = discord.ButtonStyle.secondary
        else:
            self.toggle_delete_btn.label = "Удалять старое: НЕТ"
            self.toggle_delete_btn.style = discord.ButtonStyle.danger
        await interaction.response.edit_message(embed=self.get_summary_embed(), view=self)

    async def reset_callback(self, interaction: discord.Interaction):
        self.ru_channels.clear()
        self.en_channels.clear()
        await interaction.response.edit_message(embed=self.get_summary_embed(), view=self)

    async def finish_callback(self, interaction: discord.Interaction):
        if not self.ru_channels or not self.en_channels:
            await interaction.response.send_message(
                "❌ Пожалуйста, выберите хотя бы один канал для РУССКИХ и один для АНГЛИЙСКИХ!",
                ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True)
        guild = interaction.guild

        # Удаление старых сообщений пикера, если включено
        if self.delete_old:
            to_delete = []
            for mid, info in list(multilang_data.items()):
                if info.get("guild_id") == guild.id or info.get("channel_id") == self.target_channel.id:
                    to_delete.append(mid)

            for mid in to_delete:
                try:
                    old_msg = await self.target_channel.fetch_message(int(mid))
                    await old_msg.delete()
                except Exception:
                    pass
                multilang_data.pop(mid, None)
            save_json(DATA_FILE, multilang_data)

        # Создаем роли, если их еще нет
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

        # Настраиваем права каналов (текстовые + голосовые)
        try:
            for ch in self.ru_channels:
                await ch.set_permissions(guild.default_role, view_channel=False, connect=False)
                await ch.set_permissions(ru_role, view_channel=True, connect=True)

            for ch in self.en_channels:
                await ch.set_permissions(guild.default_role, view_channel=False, connect=False)
                await ch.set_permissions(en_role, view_channel=True, connect=True)
        except discord.Forbidden:
            await interaction.followup.send(
                "⚠️ Роли созданы, но у бота не хватило прав скрыть каналы! Поднимите роль бота выше в списке ролей.",
                ephemeral=True
            )

        # Отправляем сообщение выбора языка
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
        msg = await self.target_channel.send(embed=embed)
        await msg.add_reaction("🇷🇺")
        await msg.add_reaction("🇬🇧")

        # Сохраняем данные
        multilang_data[str(msg.id)] = {
            "guild_id": guild.id,
            "channel_id": self.target_channel.id,
            "ru_role_id": ru_role.id,
            "en_role_id": en_role.id
        }
        save_json(DATA_FILE, multilang_data)

        # Обновляем публичную плашку для всех
        if self.notice_msg:
            try:
                await self.notice_msg.edit(content=f"✨ {self.admin.mention} завершил(а) настройку каналов для разных языков!")
            except Exception:
                pass

        # Отключаем элементы меню
        for child in self.children:
            child.disabled = True

        ru_mentions = ", ".join([ch.mention for ch in self.ru_channels])
        en_mentions = ", ".join([ch.mention for ch in self.en_channels])

        await interaction.edit_original_response(
            content=(
                f"🎉 **Настройка успешно завершена!**\n"
                f"- Сообщение отправлено в: {self.target_channel.mention}\n"
                f"- Русские каналы ({len(self.ru_channels)}): {ru_mentions}\n"
                f"- Английские каналы ({len(self.en_channels)}): {en_mentions}\n"
                f"- Старое сообщение удалено: {'Да' if self.delete_old else 'Нет'}"
            ),
            embed=None,
            view=self
        )

@bot.tree.command(name="multilangsetup", description="Интерактивный мастер настройки каналов по языкам")
async def slash_multilangsetup(interaction: discord.Interaction):
    if not check_member_admin(interaction.user):
        await interaction.response.send_message("❌ У вас нет роли 'Права Администратора'!", ephemeral=True)
        return

    # Публичная плашка в канале, видимая всем участникам
    notice_msg = None
    try:
        notice_msg = await interaction.channel.send(
            f"⚙️ {interaction.user.mention} настраивает каналы для разных языков..."
        )
    except Exception:
        pass

    view = MultiLangSetupView(interaction.user, interaction.channel, notice_msg)
    await interaction.response.send_message(embed=view.get_summary_embed(), view=view, ephemeral=True)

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
