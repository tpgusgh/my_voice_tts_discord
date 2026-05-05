import asyncio
import json
import os
import re
import tempfile
from pathlib import Path

import discord
from discord import app_commands
from dotenv import load_dotenv
from num2words import num2words

os.environ.setdefault("COQUI_TOS_AGREED", "1")

from TTS.api import TTS  # noqa: E402

load_dotenv()

BASE_DIR = Path(__file__).parent
TOKEN = os.getenv("DISCORD_TOKEN")
SPEAKER_WAV = str(BASE_DIR / "voice.wav")
CONFIG_PATH = BASE_DIR / "config.json"
LANGUAGE = os.getenv("TTS_LANGUAGE", "ko")

if not TOKEN:
    raise SystemExit("DISCORD_TOKEN이 .env에 설정되지 않았습니다.")
if not Path(SPEAKER_WAV).exists():
    raise SystemExit(f"음성 샘플이 없습니다: {SPEAKER_WAV}")


def load_config() -> dict:
    if CONFIG_PATH.exists():
        return json.loads(CONFIG_PATH.read_text())
    return {}


def save_config(cfg: dict) -> None:
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2))


config = load_config()


def get_tts_channel(guild_id: int) -> int | None:
    return config.get(str(guild_id), {}).get("channel_id")


def set_tts_channel(guild_id: int, channel_id: int) -> None:
    config.setdefault(str(guild_id), {})["channel_id"] = channel_id
    save_config(config)


def pick_device() -> str:
    try:
        import torch
        if torch.backends.mps.is_available():
            return "mps"
        if torch.cuda.is_available():
            return "cuda"
    except Exception:
        pass
    return "cpu"


print("TTS 모델 로드 중... (최초 실행 시 약 2GB 다운로드)")
device = pick_device()
print(f"디바이스: {device}")
tts = TTS("tts_models/multilingual/multi-dataset/xtts_v2").to(device)
print("TTS 준비 완료.")

URL_RE = re.compile(r"https?://\S+")
CUSTOM_EMOJI_RE = re.compile(r"<a?:\w+:\d+>")
MENTION_RE = re.compile(r"<@!?\d+>|<#\d+>|<@&\d+>")
EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001F9FF"
    "\U0001FA00-\U0001FAFF"
    "\U00002600-\U000027BF"
    "\U0001F1E0-\U0001F1FF"
    "✀-➿"
    "⌀-⏿"
    "⬀-⯿"
    "︀-️"
    "‍"
    "]+",
    flags=re.UNICODE,
)
NUMBER_RE = re.compile(r"\d+")
SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?。！？\n])\s+")


def _num_to_korean(match: re.Match) -> str:
    try:
        return num2words(int(match.group()), lang="ko")
    except Exception:
        return match.group()


def clean_text(text: str) -> str:
    text = URL_RE.sub("링크", text)
    text = CUSTOM_EMOJI_RE.sub("", text)
    text = MENTION_RE.sub("", text)
    text = EMOJI_RE.sub("", text)
    text = NUMBER_RE.sub(_num_to_korean, text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:300]


def split_sentences(text: str, max_chars: int = 120) -> list[str]:
    sentences = [s.strip() for s in SENTENCE_SPLIT_RE.split(text) if s.strip()]
    chunks: list[str] = []
    for s in sentences:
        if len(s) <= max_chars:
            chunks.append(s)
        else:
            for i in range(0, len(s), max_chars):
                chunks.append(s[i : i + max_chars])
    return chunks


intents = discord.Intents.default()
intents.message_content = True
intents.voice_states = True

client = discord.Client(intents=intents)
tree = app_commands.CommandTree(client)

guild_queues: dict[int, asyncio.Queue] = {}
guild_workers: dict[int, asyncio.Task] = {}


synth_lock = asyncio.Lock()


async def synth(text: str) -> str:
    out_path = tempfile.NamedTemporaryFile(suffix=".wav", delete=False).name
    async with synth_lock:
        await asyncio.to_thread(
            tts.tts_to_file,
            text=text,
            speaker_wav=SPEAKER_WAV,
            language=LANGUAGE,
            file_path=out_path,
            speed=1.15,
            temperature=0.65,
            repetition_penalty=10.0,
            top_k=50,
            top_p=0.85,
        )
    return out_path


async def play_audio(vc: discord.VoiceClient, path: str) -> None:
    done = asyncio.Event()

    def after(_err):
        client.loop.call_soon_threadsafe(done.set)

    vc.play(discord.FFmpegPCMAudio(path), after=after)
    try:
        await done.wait()
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


async def queue_worker(guild_id: int) -> None:
    queue = guild_queues[guild_id]
    while True:
        message: discord.Message = await queue.get()
        try:
            text = clean_text(message.content)
            if not text:
                continue
            author_voice = message.author.voice
            if not author_voice or not author_voice.channel:
                continue
            target_channel = author_voice.channel
            vc = message.guild.voice_client
            if vc is None:
                vc = await target_channel.connect()
            elif vc.channel.id != target_channel.id:
                await vc.move_to(target_channel)
            sentences = split_sentences(text)
            if not sentences:
                continue
            next_synth: asyncio.Task = asyncio.create_task(synth(sentences[0]))
            for i in range(len(sentences)):
                audio_path = await next_synth
                if i + 1 < len(sentences):
                    next_synth = asyncio.create_task(synth(sentences[i + 1]))
                await play_audio(vc, audio_path)
        except Exception as e:
            print(f"[worker {guild_id}] error: {e}")
        finally:
            queue.task_done()


def ensure_worker(guild_id: int) -> asyncio.Queue:
    if guild_id not in guild_queues:
        guild_queues[guild_id] = asyncio.Queue()
        guild_workers[guild_id] = client.loop.create_task(queue_worker(guild_id))
    return guild_queues[guild_id]


@client.event
async def on_ready():
    for guild in client.guilds:
        try:
            tree.copy_global_to(guild=guild)
            synced = await tree.sync(guild=guild)
            print(f"길드 {guild.name}({guild.id})에 {len(synced)}개 명령어 sync")
        except Exception as e:
            print(f"길드 {guild.id} sync 실패: {e}")
    print(f"로그인: {client.user} ({client.user.id})")
    print("/설정 으로 TTS 채널을 지정하세요.")


@client.event
async def on_message(message: discord.Message):
    if message.author.bot or not message.guild:
        return
    target_id = get_tts_channel(message.guild.id)
    if target_id is None or message.channel.id != target_id:
        return
    if not message.content:
        return
    queue = ensure_worker(message.guild.id)
    await queue.put(message)


@tree.command(name="설정", description="이 채널을 TTS 채널로 지정합니다.")
async def cmd_set(interaction: discord.Interaction):
    if not interaction.user.guild_permissions.manage_channels:
        await interaction.response.send_message("채널 관리 권한이 필요합니다.", ephemeral=True)
        return
    set_tts_channel(interaction.guild_id, interaction.channel_id)
    await interaction.response.send_message(
        f"이 채널을 TTS 채널로 지정했습니다. 보이스 채널에 들어와 메시지를 보내면 읽어드릴게요.",
        ephemeral=True,
    )


@tree.command(name="해제", description="TTS 채널 지정을 해제합니다.")
async def cmd_unset(interaction: discord.Interaction):
    if not interaction.user.guild_permissions.manage_channels:
        await interaction.response.send_message("채널 관리 권한이 필요합니다.", ephemeral=True)
        return
    config.pop(str(interaction.guild_id), None)
    save_config(config)
    await interaction.response.send_message("TTS 채널 지정을 해제했습니다.", ephemeral=True)


@tree.command(name="나가기", description="보이스 채널에서 나갑니다.")
async def cmd_leave(interaction: discord.Interaction):
    vc = interaction.guild.voice_client
    if vc:
        await vc.disconnect(force=True)
        await interaction.response.send_message("나갔습니다.", ephemeral=True)
    else:
        await interaction.response.send_message("보이스 채널에 들어가있지 않습니다.", ephemeral=True)


client.run(TOKEN)
