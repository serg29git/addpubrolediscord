import os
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

# 2. Настройка бота
intents = discord.Intents.default()
intents.message_content = True
intents.reactions = True
intents.guilds = True

bot = commands.Bot(command_prefix="!", intents=intents)

# Хранилище связок: {id_сообщения: {"role_id": int, "emoji": str}}
role_messages = {}

@bot.event
async def on_ready():
    print(f"Бот успешно запущен как {bot.user}")

@bot.command()
async def addpubrole(ctx, *, raw_args: str = None):
    # 0. Проверка ввода
    if not raw_args:
        await ctx.send("❌ Использование: `!addpubrole <название роли> [цвет] [-c] [-e эмодзи]`\nПример: `!addpubrole супер рыбко #00ff00 -e 🐟 -c`")
        return

    # 1. Проверка роли "Права Администратора"
    admin_role = discord.utils.get(ctx.author.roles, name="Права Администратора")
    is_server_admin = ctx.author.guild_permissions.administrator

    if not admin_role and not is_server_admin:
        await ctx.send("❌ У вас нет роли **'Права Администратора'** для создания ролей!")
        return

    # 2. Разбираем строку аргументов
    tokens = raw_args.split()
    target_channel = ctx.channel
    reaction_emoji = "✅"
    color_val = discord.Color.blue()
    name_parts = []

    i = 0
    while i < len(tokens):
        token = tokens[i]
        if token in ["-c", "--channel"]:
            pub_channel = discord.utils.get(ctx.guild.text_channels, name="публичные-роли")
            if not pub_channel:
                await ctx.send("❌ Канала **'публичные-роли'** не существует, создайте его!")
                return
            target_channel = pub_channel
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
        await ctx.send("❌ Укажите название роли! Пример: `!addpubrole супер рыбко -e 🐟`")
        return

    # 3. Создаем роль на сервере
    try:
        new_role = await ctx.guild.create_role(
            name=role_name, 
            color=color_val, 
            reason=f"Создано через !addpubrole от {ctx.author}"
        )
    except discord.Forbidden:
        await ctx.send("❌ У бота нет прав управлять ролями или его роль ниже создаваемой!")
        return
    except Exception as e:
        await ctx.send(f"❌ Ошибка при создании роли: `{e}`")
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
