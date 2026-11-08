"""Title classification and hard filters shared by every source.

Classification: directions are tried in `match_order`; the first enabled direction whose
`title_include` matches wins. Fragments match at a word start but may continue
("data scien" matches "data scientist", "statistic" matches "statistics").
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from agent.config import AppConfig

# Country filter for location strings (country: US in preferences.yaml). Not a user preference,
# just geography: a location is non-US if it names another country / province / region.
NON_US = re.compile(
    r"\b(canada|toronto|vancouver|montreal|ontario|quebec|british columbia|alberta|waterloo, on|uk|united kingdom|london|england|"
    r"scotland|ireland|dublin|germany|berlin|munich|france|paris|india|bangalore|bengaluru|hyderabad|pune|chennai|gurgaon|noida|"
    r"china|beijing|shanghai|shenzhen|singapore|japan|tokyo|korea|seoul|taiwan|taipei|hong kong|israel|tel aviv|australia|sydney|"
    r"melbourne|netherlands|amsterdam|switzerland|zurich|spain|madrid|barcelona|poland|warsaw|krakow|mexico|brazil|sao paulo|"
    r"sweden|stockholm|denmark|copenhagen|finland|norway|italy|milan|czech|prague|romania|portugal|lisbon|vietnam|philippines|"
    r"malaysia|uae|dubai|emea|apac|latam)\b|,\s*(ON|BC|QC|AB|NS|MB)\b",
    re.I,
)
US_HINT = re.compile(r"\b(us|usa|united states|u\.s\.)\b", re.I)


def is_us(locations: list[str]) -> bool:
    """True if any location is (or may be) in the US. Unknown location counts as US."""
    if not locations:
        return True
    return any(US_HINT.search(loc) or not NON_US.search(loc) for loc in locations)


@dataclass
class TitleRules:
    _directions: list[tuple[str, re.Pattern, re.Pattern | None]]
    _exclude: list[tuple[str, re.Pattern]]
    _agencies: list[str]

    @classmethod
    def from_config(cls, cfg: AppConfig) -> TitleRules:
        dirs = []
        for d in cfg.directions.enabled():
            inc = re.compile(r"\b(?:" + "|".join(d.title_include) + ")", re.I)
            exc = re.compile(r"\b(?:" + "|".join(d.title_exclude) + ")", re.I) if d.title_exclude else None
            dirs.append((d.short, inc, exc))
        ex = cfg.preferences.exclude
        exclude = [("senior", re.compile(ex.seniority_regex, re.I)),
                   ("phd_only", re.compile(ex.phd_only_regex, re.I)),
                   ("annotation", re.compile(ex.annotation_regex, re.I))]
        if ex.field_regex:
            exclude.append(("other_field", re.compile(ex.field_regex, re.I)))
        return cls(dirs, exclude, [a.lower() for a in ex.staffing_agencies])

    def classify(self, title: str) -> str | None:
        for short, inc, exc in self._directions:
            if inc.search(title) and not (exc and exc.search(title)):
                return short
        return None

    def exclusion(self, title: str, company: str) -> str | None:
        """Reason this posting is a hard no (D27, preferences.exclude), or None."""
        for reason, rx in self._exclude:
            if rx.search(title):
                return reason
        c = company.lower()
        if any(a in c for a in self._agencies):
            return "staffing_agency"
        return None
