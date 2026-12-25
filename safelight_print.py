"""Dark film strips from Safelight proofs, laid out by NegPy at the selected paper size."""

from collections.abc import Callable, Iterable
from dataclasses import replace
from io import BytesIO

import numpy as np
from PIL import Image

from negpy.domain.models import WorkspaceConfig
from negpy.kernel.system.i18n import tr
from negpy.features.metadata.gear_models import FilmColorType
from negpy.services.assets.gear import GearProfiles
from negpy.services.export.contact_sheet import ContactSheetService
from negpy.services.export.contact_sheet_layout import DEFAULT_DPI, ILFORD_PAPERS, MM_PER_INCH, plan_sheets
from negpy.services.export.contact_sheet_roll import SheetFrame, SheetLook, roll_label_text, sheet_look
from negpy.services.film_edge.geometry import SheetFormat, film_geometry
from safelight_app.print_settings import saved_orientation
from safelight_app.roll import latest_settings

PAPERS = {
    "8x10": ILFORD_PAPERS[3],
    "letter": ILFORD_PAPERS[5],
    "a4": ILFORD_PAPERS[4],
    "standard": ILFORD_PAPERS[6],
    "11x14": ILFORD_PAPERS[7],
}
FORMAT = SheetFormat.FULL_FRAME
PROOF_SIZE = (540, 540)


def _look(roll: dict) -> SheetLook:
    library = GearProfiles.load_library()
    name = roll.get("film", "").strip()
    stock = next((s for s in library.film_stocks if s.resolved_display_name.casefold() == name.casefold()), None)
    color = FilmColorType.BW_NEGATIVE if roll.get("bw") else FilmColorType.COLOR_NEGATIVE
    base = WorkspaceConfig()
    metadata = replace(
        base.metadata,
        film=name,
        film_stock_id=stock.id if stock else "",
        film_color_type=color.value,
        camera_model=roll.get("camera", ""),
        capture_date=roll.get("date", ""),
    )
    frames = [SheetFrame({}, replace(base, metadata=metadata))]
    label = roll_label_text(roll["title"], frames, library)
    return replace(sheet_look(frames, FORMAT, label, library), black=10)


class ContactPrint:
    def __init__(
        self,
        roll: dict,
        proof: Callable[[dict, int, tuple[int, int], bool], Image.Image],
        paper: str = "standard",
        keepers: bool = False,
        marks: bool = False,
        *,
        indices: Iterable[int] | None = None,
    ):
        self.roll = roll
        self.proof = proof
        self.paper = PAPERS[paper]
        self.marks = marks and not keepers
        rows = roll["frames"]
        source = range(len(rows)) if indices is None else indices
        requested = [i for i in source if not keepers or rows[i]["status"] == "keep"]
        if any("preview_sha256" in rows[i] for i in requested):
            raise ValueError(tr("Wait for the original proofs before printing the sheet."))
        self.indices = [i for i in requested if "error" not in rows[i]]
        self.count = len(self.indices)
        self.omitted = len(requested) - self.count
        self.look = _look(roll)
        self.plan = plan_sheets(self.paper.width, self.paper.height, film_geometry(FORMAT), self.count)
        self.pages = len(self.plan.pages)

    def render(self, page: int, dpi: int = 150) -> Image.Image:
        if not 0 <= page < self.pages:
            raise IndexError(page)
        tiles: list[np.ndarray | None] = [None] * self.count
        turns = [0] * self.count
        for slot in self.plan.pages[page].slots():
            i = self.indices[slot]
            image = self.proof(self.roll, i, PROOF_SIZE, self.marks)
            orientation = saved_orientation(latest_settings(self.roll["frames"][i]))
            turns[slot] = orientation.strip_turns(image.width / image.height, self.plan.geometry)
            tiles[slot] = np.asarray(image)
        sheet = ContactSheetService.render_sheet(self.plan, page, tiles, turns, dpi / MM_PER_INCH, self.look, numbers=self.indices)
        return Image.fromarray(sheet)

    def pdf(self) -> bytes:
        if not self.pages:
            raise ValueError(self.plan.reason)
        pages = [self.render(i, DEFAULT_DPI) for i in range(self.pages)]
        # Use the exact paper size even when the raster rounds to a whole pixel.
        dpi = (pages[0].width * MM_PER_INCH / self.paper.width, pages[0].height * MM_PER_INCH / self.paper.height)
        stream = BytesIO()
        pages[0].save(stream, "PDF", dpi=dpi, quality=95, save_all=True, append_images=pages[1:])
        return stream.getvalue()
