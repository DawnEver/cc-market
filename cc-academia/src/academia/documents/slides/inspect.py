"""Describe a deck: slide size, layouts, and every shape with its geometry and slot label.

Usage:
    academia slides inspect <deck.pptx> [--slides 3,19] [--json]

Slot labels (title, image[0], text[1], table[0] …) are exactly the order academia slides build fills a
pattern in: reading order — rows top→bottom, then left→right. `static` shapes are copied verbatim.
"""

from pptx import Presentation

from academia.documents.slides import lib


def inspect(path, only=None):
    prs = Presentation(path)
    info = {
        "path": str(path),
        "slide_width_in": lib.inches(prs.slide_width),
        "slide_height_in": lib.inches(prs.slide_height),
        "slide_count": len(prs.slides),
        "layouts": [layout.name for layout in prs.slide_layouts],
        "slides": [],
    }
    for n, slide in enumerate(prs.slides, start=1):
        if only and n not in only:
            continue
        labels = lib.slot_map(slide)
        shapes = []
        for shape in slide.shapes:
            text = shape.text_frame.text if shape.has_text_frame else ""
            shapes.append(
                {
                    "id": shape.shape_id,
                    "name": shape.name,
                    "kind": lib.classify(shape),
                    "slot": labels.get(shape.shape_id),
                    "left_in": lib.inches(shape.left),
                    "top_in": lib.inches(shape.top),
                    "width_in": lib.inches(shape.width),
                    "height_in": lib.inches(shape.height),
                    "text": " / ".join(text.split("\n"))[:80],
                }
            )
        info["slides"].append(
            {
                "index": n,
                "slide_id": slide.slide_id,
                "layout": slide.slide_layout.name,
                "shapes": shapes,
            }
        )
    return info


def report_markdown(info):
    """The inspect report as Markdown: layouts, then per slide its shapes and geometry."""
    out = [
        f"# {info['path']}",
        "",
        f"{info['slide_width_in']} x {info['slide_height_in']} in, {info['slide_count']} slides",
        "",
        "## Layouts",
        "",
    ]
    out += [f"{i}. {name}" for i, name in enumerate(info["layouts"], start=1)]
    for s in info["slides"]:
        out += [
            "",
            f"## Slide {s['index']} · {s['layout']}",
            "",
            "| slot | name | kind | left | top | width | height | text |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for sh in s["shapes"]:
            text = sh["text"].replace("|", "\\|")
            out.append(
                f"| {sh['slot'] or ''} | {sh['name']} | {sh['kind']} | {sh['left_in']} | "
                f"{sh['top_in']} | {sh['width_in']} | {sh['height_in']} | {text} |"
            )
    return "\n".join(out) + "\n"
