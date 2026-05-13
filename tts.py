import asyncio
import os
import hashlib
from pathlib import Path

CACHE_DIR = Path("tts_cache")
CACHE_DIR.mkdir(exist_ok=True)


async def get_audio(word: str) -> str | None:
    """
    Generate TTS audio for a Greek word using gTTS.
    Returns path to .ogg file or None on failure.
    """
    try:
        from gtts import gTTS
        safe = hashlib.md5(word.encode()).hexdigest()
        path = CACHE_DIR / f"{safe}.ogg"

        if path.exists():
            return str(path)

        tts = gTTS(text=word, lang="el")
        mp3_path = CACHE_DIR / f"{safe}.mp3"
        tts.save(str(mp3_path))

        # Convert mp3 -> ogg using pydub (or just return mp3)
        try:
            from pydub import AudioSegment
            audio = AudioSegment.from_mp3(str(mp3_path))
            audio.export(str(path), format="ogg", codec="libopus")
            mp3_path.unlink(missing_ok=True)
            return str(path)
        except Exception:
            # Return mp3 if pydub not available
            return str(mp3_path)

    except Exception as e:
        print(f"TTS error for '{word}': {e}")
        return None
