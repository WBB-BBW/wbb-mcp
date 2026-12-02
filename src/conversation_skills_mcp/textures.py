"""Deterministic procedural grayscale textures, preserved separately from subjects."""

import hashlib
import random
from PIL import Image


def create(path, width, height, seed, key, amount):
    derived = int.from_bytes(
        hashlib.sha256(f"{seed}:{key}".encode()).digest()[:8], "big"
    )
    rng = random.Random(derived)
    # Stable stream, independent of other assets and render order.
    pixels = bytes(
        max(0, min(255, round(128 + rng.gauss(0, amount * 1.28))))
        for _ in range(width * height)
    )
    im = Image.frombytes("L", (width, height), pixels).convert("RGB")
    im.save(path)
    return str(path)


def spray(path, width, height, seed):
    from PIL import ImageDraw

    rng = random.Random(seed)
    image = Image.new("RGBA", (width, height))
    draw = ImageDraw.Draw(image)
    colors = ["#1bdfff", "#f029c9", "#d2fa42"]
    for _ in range(max(8, width * height // 10000)):
        x, y = rng.randrange(width), rng.randrange(height)
        radius = max(5, min(width, height) * 0.08)
        for _ in range(90):
            px, py = x + rng.gauss(0, radius), y + rng.gauss(0, radius)
            size = rng.choice([0.25, 0.4, 0.5, 0.8, 1])
            draw.ellipse(
                (px - size, py - size, px + size, py + size), fill=rng.choice(colors)
            )
    image.save(path)
    return str(path)
