from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw


def generate_thane_icon(out_path: Path) -> Path:
    """Render a crisp multi-resolution royal-blue & gold shield icon for Thane SP."""
    size = 512
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Outer dark navy medallion
    draw.ellipse((16, 16, size - 16, size - 16), fill=(15, 35, 72, 255), outline=(218, 175, 58, 255), width=18)

    # Shield silhouette (royal blue with gold rim)
    shield_outer = [
        (116, 112),
        (396, 112),
        (396, 268),
        (256, 424),
        (116, 268),
    ]
    draw.polygon(shield_outer, fill=(24, 78, 162, 255), outline=(245, 203, 92, 255))
    draw.line([*shield_outer, shield_outer[0]], fill=(245, 203, 92, 255), width=14, joint="curve")

    # Inner highlight & central sword/cross emblem in gold
    draw.rectangle((240, 146, 272, 360), fill=(248, 215, 112, 255))
    draw.rectangle((164, 212, 348, 242), fill=(248, 215, 112, 255))
    # Crown/hilt diamond
    draw.polygon([(256, 128), (284, 156), (256, 184), (228, 156)], fill=(255, 236, 160, 255))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(
        out_path,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    return out_path


if __name__ == "__main__":
    p = Path(__file__).resolve().parent / "thane_icon.ico"
    generate_thane_icon(p)
    print(f"Generated {p}")
