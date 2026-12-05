import os
import threading
from http.server import HTTPServer, BaseHTTPRequestHandler
import discord
from discord.ext import commands

# 1. Заглушка-сервер, чтобы бесплатный Render не засыпал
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

# Хранилище связок: {id_сообщения: id_роли}
role_messages = {}

@bot.event
async def on_ready():
    print(f"Бот успешно запущен как {bot.user}")

@bot.command()
@commands.has_permissions(manage_roles=True)
async def addpubrole(ctx, role_name: str, hex_color: str):
    # Преобразуем hex в цвет (например, #0000FF или 0000FF)
    clean_hex = hex_color.replace("#", "")
    try:
        color_val = discord.Color(int(clean_hex, 16))
    except ValueError:
        await ctx.send("Неверный формат HEX-цвета! Пример: #3498db")
        return

    # Создаем саму роль
    new_role = await ctx.guild.create_role(
        name=role_name, 
        color=color_val, 
        reason=f"Создано через !addpubrole от {ctx.author}"
    )

    # Делаем Embed (как на твоём рисунке)
    embed = discord.Embed(
        title="Reaction Roles",
        description=f"Роль **'{role_name}'** добавлена!\nRole **'{role_name}'** added!\n\nНажмите ✅ чтобы получить роль.",
        color=color_val
    )
    embed.set_footer(text=f"ID роли: {new_role.id}")

    msg = await ctx.send(embed=embed)
    await msg.add_reaction("✅")
    role_messages[msg.id] = new_role.id

@bot.event
async def on_raw_reaction_add(payload):
    if payload.user_id == bot.user.id:
        return
    if payload.message_id in role_messages and str(payload.emoji) == "✅":
        guild = bot.get_guild(payload.guild_id)
        role = guild.get_role(role_messages[payload.message_id])
        member = guild.get_member(payload.user_id)
        if role and member:
            await member.add_roles(role)

@bot.event
async def on_raw_reaction_remove(payload):
    if payload.message_id in role_messages and str(payload.emoji) == "✅":
        guild = bot.get_guild(payload.guild_id)
        role = guild.get_role(role_messages[payload.message_id])
        member = guild.get_member(payload.user_id)
        if role and member:
            await member.remove_roles(role)

# Безопасный запуск через переменную окружения Render
token = os.environ.get("DISCORD_TOKEN")
if token:
    bot.run(token)
else:
    print("ОШИБКА: Переменная DISCORD_TOKEN не найдена в Render!")
