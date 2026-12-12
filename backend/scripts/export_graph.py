"""Export the compiled LangGraph Mermaid diagram and JPG image into docs/."""

from __future__ import annotations

import io
from pathlib import Path

from PIL import Image

from talent_scout.graph import build_graph

_DEFAULT_DOCS_DIR = Path(__file__).resolve().parents[2] / "docs"


def export_mermaid(docs_dir: Path = _DEFAULT_DOCS_DIR) -> tuple[Path, Path, Path]:
    """Generate Mermaid (.mmd, .md) and JPG (.jpg) from LangGraph under docs/."""
    docs_dir.mkdir(parents=True, exist_ok=True)
    drawable = build_graph().get_graph()

    raw_mermaid = drawable.draw_mermaid(with_styles=False).strip()
    mermaid = raw_mermaid.replace("graph TD;", "graph TD", 1)

    mmd_path = docs_dir / "graph.mmd"
    mmd_path.write_text(mermaid + "\n", encoding="utf-8")

    arch_path = docs_dir / "architecture.md"
    arch_path.write_text(
        "# Talent Market Scout — Graph Architecture\n\n"
        "Generated from `talent_scout.graph.build_graph().get_graph().draw_mermaid()`.\n\n"
        f"```mermaid\n{mermaid}\n```\n",
        encoding="utf-8",
    )

    png_bytes = drawable.draw_mermaid_png()
    with Image.open(io.BytesIO(png_bytes)) as img:
        rgba = img.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.split()[3])
        jpg_path = docs_dir / "graph.jpg"
        background.save(jpg_path, format="JPEG", quality=95)

    return mmd_path, arch_path, jpg_path


if __name__ == "__main__":
    mmd, arch, jpg = export_mermaid()
    print(f"Saved {mmd}, {arch}, and {jpg}")
