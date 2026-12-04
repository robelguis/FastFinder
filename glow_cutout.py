from pathlib import Path
from PIL import Image, ImageFilter, ImageOps, UnidentifiedImageError
from rembg import new_session, remove


def add_character_glow(
    cutout_rgba: Image.Image,
    glow_color: tuple[int, int, int] = (255, 215, 110),
    glow_radius: float = 18.0,
    glow_strength: float = 1.35,
    padding: int = 36,
) -> Image.Image:
    """Render a soft outer glow behind an RGBA cutout with a transparent background."""
    rgba = cutout_rgba.convert("RGBA")
    w, h = rgba.size

    # Pad the canvas so blurred glow rays are not clipped at image borders.
    canvas_w = w + padding * 2
    canvas_h = h + padding * 2

    subject_layer = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
    subject_layer.paste(rgba, (padding, padding), rgba)

    # Extract alpha mask and blur it to create a soft halo behind the character.
    alpha = subject_layer.getchannel("A")
    blurred_alpha = alpha.filter(ImageFilter.GaussianBlur(radius=glow_radius))

    # Boost or scale glow intensity smoothly.
    if glow_strength != 1.0:
        blurred_alpha = blurred_alpha.point(
            lambda px: min(255, int(px * glow_strength))
        )

    glow_layer = Image.new("RGBA", (canvas_w, canvas_h), (*glow_color, 0))
    glow_layer.putalpha(blurred_alpha)

    # Composite glow underneath the crisp character cutout.
    return Image.alpha_composite(glow_layer, subject_layer)


def process_images(
    input_dir: Path,
    output_dir: Path,
    model_name: str = "u2net",
    glow_color: tuple[int, int, int] = (255, 215, 110),
    glow_radius: float = 18.0,
    glow_strength: float = 1.35,
    padding: int = 36,
) -> None:
    if not input_dir.exists():
        print(f"Input directory not found: {input_dir}")
        return

    output_dir.mkdir(parents=True, exist_ok=True)
    session = new_session(model_name)

    supported_exts = {".png", ".jpg", ".jpeg", ".jfif", ".webp"}
    files = [
        p for p in sorted(input_dir.iterdir())
        if p.is_file()
        and p.suffix.lower() in supported_exts
        and not p.stem.endswith("_glow")
    ]

    if not files:
        print(f"No supported images found in {input_dir}")
        return

    for src_path in files:
        try:
            with Image.open(src_path) as raw_img:
                # Respect EXIF orientation before background removal.
                oriented = ImageOps.exif_transpose(raw_img)
                cutout = remove(oriented, session=session)
        except (UnidentifiedImageError, OSError) as exc:
            print(f"Skipping unreadable image {src_path} ({src_path.stat().st_size if src_path.exists() else 0} bytes): {exc}")
            continue

        result = add_character_glow(
            cutout_rgba=cutout,
            glow_color=glow_color,
            glow_radius=glow_radius,
            glow_strength=glow_strength,
            padding=padding,
        )

        out_path = output_dir / f"{src_path.stem}_glow.png"
        result.save(out_path, format="PNG")
        print(f"Saved: {out_path}")


if __name__ == "__main__":
    INPUT_FOLDER = Path("app/static")
    OUTPUT_FOLDER = Path("app/static/glow_characters")

    process_images(
        input_dir=INPUT_FOLDER,
        output_dir=OUTPUT_FOLDER,
        model_name="u2net",          # Try "isnet-general-use" for crisper edges
        glow_color=(255, 210, 105), # Warm golden rim glow (R, G, B)
        glow_radius=18.0,           # Softness spread in pixels
        glow_strength=1.35,         # Glow brightness multiplier
        padding=36,                 # Extra room around edges so glow doesn't clip
    )
