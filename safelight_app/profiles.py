"""Frame print choices from NegPy's stock and filter catalogs."""

from dataclasses import dataclass, replace

from negpy.features.exposure.models import BwFilter
from negpy.features.exposure.papers import DEFAULT_PROFILE_KEY, profiles_for_mode, resolve_paper
from negpy.features.process.models import ProcessMode, with_process_mode
from negpy.kernel.system.i18n import tr
from safelight_engine import print_base, snapshot


def filter_names():
    return {
        BwFilter.NONE: tr("None"),
        BwFilter.YELLOW_8: tr("Yellow #8"),
        BwFilter.DEEP_YELLOW_15: tr("Deep Yellow #15"),
        BwFilter.ORANGE_21: tr("Orange #21"),
        BwFilter.RED_25: tr("Red #25"),
        BwFilter.YELLOW_GREEN_11: tr("Yellow-Green #11"),
        BwFilter.GREEN_58: tr("Green #58"),
    }


@dataclass(frozen=True)
class Profile:
    mode: ProcessMode
    paper: str = DEFAULT_PROFILE_KEY
    filter: BwFilter = BwFilter.NONE

    @classmethod
    def read(cls, row, saved):
        flat = saved.get("negpy_v1", row["config"])
        mode = ProcessMode(flat.get("process_mode", ProcessMode.C41))
        paper = saved.get("paper", flat.get("paper_profile", DEFAULT_PROFILE_KEY))
        contrast = BwFilter(flat.get("bw_filter", BwFilter.NONE)) if mode == ProcessMode.BW else BwFilter.NONE
        return cls(mode, paper, contrast)

    @property
    def mono(self):
        return self.mode == ProcessMode.BW

    @property
    def title(self):
        if self.paper == DEFAULT_PROFILE_KEY:
            if not self.mono:
                return tr("Adobe RGB")
            if self.filter == BwFilter.NONE:
                return tr("Black & White")
            return tr("B&W") + " · " + filter_names()[self.filter]
        stock = resolve_paper(self.paper)
        return stock.short if stock.medium == "digital" else tr(stock.label)

    def settings(self, row, saved):
        if self == self.read(row, saved):
            return saved
        base = print_base(row, saved)
        config = with_process_mode(base, self.mode)
        exposure = replace(config.exposure, paper_profile=self.paper, bw_filter=self.filter)
        # A saved zero intensity is a color edit. NegPy resets it when leaving monochrome.
        return snapshot(saved, replace(config, exposure=exposure, lab=base.lab))


def profile_groups(color):
    c41, bw = ProcessMode.C41, ProcessMode.BW
    stocks = profiles_for_mode(c41) if color else []
    digital = [Profile(c41, key) for key, stock in stocks if stock.medium == "digital"]
    groups = {tr("Digital"): [*digital, Profile(bw)]}
    if color:
        groups[tr("Color Paper")] = [Profile(c41, key) for key, stock in stocks if stock.medium == "paper"]
    groups[tr("B&W Paper")] = [Profile(bw, key) for key, stock in profiles_for_mode(bw) if stock.medium == "paper"]
    if color:
        groups[tr("B&W Filters")] = [Profile(bw, filter=f) for f in BwFilter]
        groups[tr("Print Film")] = [Profile(c41, key) for key, stock in stocks if stock.medium == "film"]
    return groups
