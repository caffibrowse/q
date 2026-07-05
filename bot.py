import os
import sys
import uuid
import asyncio
import discord
from discord.ext import commands
from discord import app_commands
from dotenv import load_dotenv
import asyncpg

load_dotenv()

TOKEN = os.getenv("DISCORD_TOKEN")
DB_URL = os.getenv("DATABASE_URL")
ADMIN_KEY = os.getenv("ADMIN_KEY")

if not TOKEN:
    raise RuntimeError("Missing DISCORD_TOKEN")
if not DB_URL:
    raise RuntimeError("Missing DATABASE_URL")
if not ADMIN_KEY:
    raise RuntimeError("Missing ADMIN_KEY")

bot = commands.Bot(command_prefix="!", intents=discord.Intents.default())

pool = None
bot_state = "ACTIVE"


# ----------------------------
# DB INIT
# ----------------------------
async def init_db():
    global pool
    pool = await asyncpg.create_pool(DB_URL)


# ----------------------------
# ADMIN CHECK
# ----------------------------
async def check_admin(interaction: discord.Interaction, key: str):
    if key != ADMIN_KEY:
        await interaction.response.send_message("⛔ Invalid admin key", ephemeral=True)
        return False
    return True


# ----------------------------
# STATE CHECK
# ----------------------------
async def is_disabled(interaction: discord.Interaction):
    global bot_state
    if bot_state == "DISABLED":
        await interaction.response.send_message("⛔ Bot temporarily disabled", ephemeral=True)
        return True
    return False


# ----------------------------
# POLL VIEW
# ----------------------------
class PollView(discord.ui.View):
    def __init__(self, poll_id, options):
        super().__init__(timeout=None)

        self.poll_id = poll_id
        self.options = options
        self.is_open = True

        for opt in options:
            self.add_item(self.PollButton(opt, self))

    def close_poll(self):
        self.is_open = False
        for item in self.children:
            item.disabled = True

    class PollButton(discord.ui.Button):
        def __init__(self, label, view):
            super().__init__(label=label, style=discord.ButtonStyle.primary)
            self.label_text = label
            self.view_ref = view

        async def callback(self, interaction: discord.Interaction):

            if not self.view_ref.is_open:
                await interaction.response.send_message("⛔ Poll closed", ephemeral=True)
                return

            await pool.execute(
                "INSERT INTO poll_votes (poll_id, option, user_id) VALUES ($1, $2, $3)",
                self.view_ref.poll_id,
                self.label_text,
                str(interaction.user.id)
            )

            await interaction.response.send_message(
                f"⚡ Voted **{self.label_text}**",
                ephemeral=True
            )


# ----------------------------
# READY
# ----------------------------
@bot.event
async def on_ready():
    global pool
    await init_db()
    await bot.tree.sync()
    print(f"🟢 Logged in as {bot.user}")


# ----------------------------
# CREATE POLL
# ----------------------------
@bot.tree.command(name="poll")
async def poll(interaction: discord.Interaction, name: str, options: str):

    if await is_disabled(interaction):
        return

    poll_id = str(uuid.uuid4())
    items = [x.strip() for x in options.split("|") if x.strip()]

    if len(items) < 2:
        await interaction.response.send_message("Need 2+ options", ephemeral=True)
        return

    await pool.execute(
        "INSERT INTO polls (id, name, status) VALUES ($1, $2, 'open')",
        poll_id,
        name
    )

    for opt in items:
        await pool.execute(
            "INSERT INTO poll_options (poll_id, option) VALUES ($1, $2)",
            poll_id,
            opt
        )

    view = PollView(poll_id, items)

    embed = discord.Embed(
        title=f"📊 {name}",
        description=f"Poll created.\nID: `{poll_id}`\nVote below 👇",
        color=0x00ffcc
    )

    await interaction.response.send_message(embed=embed, view=view)


# ----------------------------
# RESULTS
# ----------------------------
@bot.tree.command(name="poll_results")
async def poll_results(interaction: discord.Interaction, poll_id: str):

    if await is_disabled(interaction):
        return

    rows = await pool.fetch("""
        SELECT option, COUNT(*) AS votes
        FROM poll_votes
        WHERE poll_id=$1
        GROUP BY option
    """, poll_id)

    text = "\n".join(f"{r['option']} → {r['votes']}" for r in rows)

    embed = discord.Embed(
        title="📊 Results",
        description=f"Poll ID: `{poll_id}`\n\n{text or 'No votes yet'}",
        color=0xffcc00
    )

    await interaction.response.send_message(embed=embed)


# ----------------------------
# CLOSE / OPEN / PAUSE
# ----------------------------
@bot.tree.command(name="poll_close")
async def poll_close(interaction: discord.Interaction, poll_id: str):
    await pool.execute("UPDATE polls SET status='closed' WHERE id=$1", poll_id)
    await interaction.response.send_message(f"⛔ Closed `{poll_id}`")


@bot.tree.command(name="poll_open")
async def poll_open(interaction: discord.Interaction, poll_id: str):
    await pool.execute("UPDATE polls SET status='open' WHERE id=$1", poll_id)
    await interaction.response.send_message(f"▶ Opened `{poll_id}`")


@bot.tree.command(name="poll_pause")
async def poll_pause(interaction: discord.Interaction, poll_id: str):
    await pool.execute("UPDATE polls SET status='paused' WHERE id=$1", poll_id)
    await interaction.response.send_message(f"⏸ Paused `{poll_id}`")


# ----------------------------
# TEMP DISABLE / ENABLE
# ----------------------------
@bot.tree.command(name="temp_disable")
async def temp_disable(interaction: discord.Interaction, key: str):

    global bot_state

    if not await check_admin(interaction, key):
        return

    bot_state = "DISABLED"
    await interaction.response.send_message("⛔ Bot disabled")


@bot.tree.command(name="temp_enable")
async def temp_enable(interaction: discord.Interaction, key: str):

    global bot_state

    if not await check_admin(interaction, key):
        return

    bot_state = "ACTIVE"
    await interaction.response.send_message("▶ Bot enabled")


# ----------------------------
# RESTART
# ----------------------------
@bot.tree.command(name="restart")
async def restart(interaction: discord.Interaction, key: str):

    if not await check_admin(interaction, key):
        return

    await interaction.response.send_message("🔁 Restarting...")

    os.execv(sys.executable, [sys.executable] + sys.argv)


# ----------------------------
# SHUTDOWN
# ----------------------------
@bot.tree.command(name="shutdown")
async def shutdown(interaction: discord.Interaction, key: str):

    if not await check_admin(interaction, key):
        return

    await interaction.response.send_message("🛑 Shutting down...")

    await bot.close()


# ----------------------------
# RUN
# ----------------------------
bot.run(TOKEN)