"""
Puts the pictures of a game's new items together into one image, since a feed post shows one image per game.
"""

import asyncio
import io
import logging
import math
from statistics import median

import httpx
from PIL import Image, ImageDraw, ImageFont

WIDTH = 960
GAP = 8
RADIUS = 6
MAX_TILES = 12
MAX_UPSCALE = 3
MIN_ASPECT = 0.75
MAX_ASPECT = 16 / 9
WIDE = 1.5
BACKGROUND = (23, 26, 33)
TILE = (35, 40, 49)
TEXT = (199, 213, 224)
DOWNLOADS = 6

logger = logging.getLogger(__name__)


async def build(client: httpx.AsyncClient, urls: list[str]) -> bytes | None:
    """
    A JPEG of up to 12 of the pictures, the last tile counting the rest when there are more. None when none load.
    """
    shown = urls if len(urls) <= MAX_TILES else urls[: MAX_TILES - 1]
    limit = asyncio.Semaphore(DOWNLOADS)

    async def download(url: str) -> bytes | None:
        async with limit:
            try:
                response = await client.get(url, timeout=30)
                response.raise_for_status()
            except (httpx.HTTPError, httpx.InvalidURL):
                logger.warning("Could not download %s", url)
                return None
            return response.content

    downloads = await asyncio.gather(*(download(url) for url in shown))
    pictures = [picture for picture in downloads if picture]
    if not pictures:
        return None
    return await asyncio.to_thread(compose, pictures, len(urls) - len(shown))


def compose(pictures: list[bytes], more: int) -> bytes | None:
    """
    Lays the pictures out in a grid of equal tiles shaped like most of them, centring the last row. Only their sizes
    are read first. Then each is decoded at about the size it's shown and pasted in turn, so the bot's small memory
    never holds more than one full picture.
    """
    readable: list[bytes] = []
    sizes: list[tuple[int, int]] = []
    for picture in pictures:
        try:
            with Image.open(io.BytesIO(picture)) as image:
                sizes.append(image.size)
            readable.append(picture)
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
            logger.warning("Could not read a picture")
    if not readable:
        return None

    tiles = len(readable) + (1 if more else 0)
    aspect = min(max(median(width / height for width, height in sizes), MIN_ASPECT), MAX_ASPECT)
    columns = _columns(tiles, wide=aspect >= WIDE)
    tile_width = (WIDTH - GAP * (columns + 1)) // columns
    tile_height = round(tile_width / aspect)
    rows = math.ceil(tiles / columns)
    canvas = Image.new("RGB", (WIDTH, rows * tile_height + GAP * (rows + 1)), BACKGROUND)
    draw = ImageDraw.Draw(canvas)

    for index in range(tiles):
        row, column = divmod(index, columns)
        in_row = min(columns, tiles - row * columns)
        left = GAP + column * (tile_width + GAP) + (columns - in_row) * (tile_width + GAP) // 2
        top = GAP + row * (tile_height + GAP)
        draw.rounded_rectangle((left, top, left + tile_width - 1, top + tile_height - 1), RADIUS, fill=TILE)

        if index < len(readable):
            fitted = _fitted(readable[index], tile_width, tile_height)
            if fitted is not None:
                position = (left + (tile_width - fitted.width) // 2, top + (tile_height - fitted.height) // 2)
                canvas.paste(fitted, position, fitted)
        else:
            font = ImageFont.load_default(size=max(16, tile_height // 4))
            draw.text(
                (left + tile_width / 2, top + tile_height / 2), f"+{more}", fill=TEXT, font=font, anchor="mm")

    output = io.BytesIO()
    canvas.save(output, "JPEG", quality=85, optimize=True)
    return output.getvalue()


def _fitted(picture: bytes, width: int, height: int) -> Image.Image | None:
    """
    A picture scaled to fit a tile. JPEGs are decoded at a fraction of their size when that's still big enough.
    """
    try:
        with Image.open(io.BytesIO(picture)) as image:
            image.seek(0)
            scale = min(width / image.width, height / image.height, MAX_UPSCALE)
            size = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
            image.draft("RGB", size)
            return image.convert("RGBA").resize(size, Image.Resampling.LANCZOS)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        logger.warning("Could not read a picture")
        return None


def _columns(tiles: int, *, wide: bool) -> int:
    """
    How many tiles go in a row: fewer for wide pictures like backgrounds, and rows that fill evenly where possible.
    """
    if tiles == 1:
        return 1
    if wide:
        return 2 if tiles <= 4 else 3
    if tiles in {2, 4}:
        return 2
    if tiles in {3, 5, 6, 9}:
        return 3
    return 4
