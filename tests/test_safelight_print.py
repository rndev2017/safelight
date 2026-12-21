from copy import deepcopy
import re

from PIL import Image
import pytest

from negpy.services.export.contact_sheet import ContactSheetService
from safelight_print import ContactPrint


def roll(count=37):
    return {
        "title": "Seattle HP5",
        "film": "Ilford HP5 Plus",
        "camera": "Leica M6",
        "date": "2026-02-01",
        "bw": True,
        "frames": [
            {
                "status": "reject" if i % 3 == 2 else "keep",
                "note": "Private review note",
                "history": [{"settings": {"q": 0, "m": False}}],
            }
            for i in range(count)
        ],
    }


def proof(data, i, size, marks):
    return Image.new("RGB", (120, 80), "red" if marks else "white")


@pytest.mark.parametrize(
    ("paper", "width", "height", "pages"),
    [
        ("8x10", 203.2, 254, 2),
        ("letter", 215.9, 279.4, 2),
        ("a4", 210, 297, 2),
        ("standard", 241.3, 304.8, 1),
        ("11x14", 279.4, 355.6, 1),
    ],
)
def test_dark_print_size_and_pdf_pages(paper, width, height, pages):
    data = roll()
    job = ContactPrint(data, proof, paper=paper)
    assert job.pages == pages
    assert job.count == 37
    assert ContactPrint(data, proof, paper=paper, keepers=True).pages == 1
    image = job.render(0)
    assert image.size == (round(width * 150 / 25.4), round(height * 150 / 25.4))
    assert image.getpixel((0, 0)) == (10, 10, 10)
    pdf = job.pdf()
    assert b"Private review note" not in pdf
    boxes = re.findall(rb"/MediaBox\s*\[\s*0 0 ([\d.]+) ([\d.]+)\s*\]", pdf)
    assert len(boxes) == pages
    for w, h in boxes:
        assert (float(w), float(h)) == pytest.approx((width * 72 / 25.4, height * 72 / 25.4))


def test_kept_frames_print_clean_with_original_numbers(monkeypatch):
    seen = []
    render = ContactSheetService.render_sheet

    def inspect(*args, numbers):
        seen.append(numbers)
        return render(*args, numbers=numbers)

    monkeypatch.setattr(ContactSheetService, "render_sheet", staticmethod(inspect))
    data = roll(5)
    before = deepcopy(data)
    kept = ContactPrint(data, proof, keepers=True, marks=True)
    assert kept.count == 4 and not kept.marks
    clean = kept.render(0)
    assert seen == [[0, 1, 3, 4]]
    assert clean.tobytes() == ContactPrint(data, proof, indices=[0, 1, 3, 4]).render(0).tobytes()
    assert data == before


def test_only_requested_page_reads_proofs_and_reports_failures():
    calls = []

    def record(data, index, size, marks):
        calls.append((index, marks))
        return proof(data, index, size, marks)

    data = roll()
    data["frames"][1]["error"] = "Broken scan"
    job = ContactPrint(data, record, paper="letter", marks=True)
    assert job.omitted == 1 and job.count == 36 and 1 not in job.indices
    job.render(1)
    assert calls == [(i, True) for i in range(job.plan.capacity + 1, 37)]
    assert job.indices == ContactPrint(data, proof).indices


def test_stock_edges_and_label_follow_the_roll():
    job = ContactPrint(roll(1), proof)
    assert job.look.label == "Seattle HP5 · Ilford HP5 Plus · Leica M6 · 2026-02-01"
    assert job.look.edge.layout == "ilford"
    assert job.look.edge.text == "HP5 PLUS"
    assert not job.look.white_paper
    custom = ContactPrint(dict(roll(1), film="Custom Film", bw=False), proof)
    assert "Custom Film" in custom.look.label
    assert custom.look.palette == "color" and not custom.look.white_paper


def test_upright_portrait_lies_clockwise_along_the_strip():
    def portrait(*_):
        image = Image.new("RGB", (80, 120), "red")
        image.paste("blue", (0, 0, 80, 60))
        return image

    job = ContactPrint(roll(1), portrait)
    strip = job.plan.pages[0].strips[0]
    image = job.render(0, dpi=254)
    y = round((strip.y + job.plan.geometry.width / 2) * 10)
    assert image.getpixel((round((strip.x + 10) * 10), y)) == (255, 0, 0)
    assert image.getpixel((round((strip.x + 28) * 10), y)) == (0, 0, 255)


def test_empty_keeper_selection_cannot_print():
    data = roll(1)
    data["frames"][0]["status"] = "reject"
    job = ContactPrint(data, proof, keepers=True)
    assert job.pages == 0 and job.count == 0
    with pytest.raises(ValueError):
        job.pdf()
    with pytest.raises(IndexError):
        job.render(0)
