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
    r"sweden|stockholm|denmark|copenhagen|finland|norway|italy|milan|czech(?:ia)?|prague|romania|portugal|lisbon|vietnam|philippines|"
    r"malaysia|kuala lumpur|uae|dubai|mumbai|delhi|new delhi|kolkata|ahmedabad|manila|jakarta|indonesia|thailand|bangkok|"
    r"hanoi|ho chi minh|new zealand|auckland|argentina|buenos aires|chile|colombia|bogota|medellin|peru|lima, peru|"
    r"guadalajara|monterrey|egypt|cairo|turkey|istanbul|greece|athens|hungary|budapest|austria|vienna|belgium|brussels|"
    r"luxembourg|edinburgh|manchester|belfast|south africa|johannesburg|cape town|kenya|nairobi|nigeria|lagos|saudi|riyadh|"
    r"qatar|doha|serbia|belgrade|croatia|zagreb|ukraine|kyiv|bulgaria|sofia, bg|slovakia|bratislava|estonia|tallinn|"
    r"latvia|riga|lithuania|vilnius|iceland|jiangsu|guangdong|zhejiang|suzhou|hangzhou|nanjing|chengdu|wuhan|"
    r"russia|belarus|minsk|slovenia|ljubljana|north macedonia|monaco|guernsey|(?<!new )jersey(?! city)|faroe|andorra|"
    r"svalbard|liechtenstein|san marino|vatican|holy see|malta|albania|moldova|isle of man|åland|aland islands|gibraltar|"
    r"montenegro|bosnia|kosovo|cyprus|tbilisi|armenia|yerevan|azerbaijan|kazakhstan|pakistan|karachi|lahore|"
    r"bangladesh|dhaka|sri lanka|colombo|nepal|morocco|tunisia|ghana|europe|emea|apac|latam|"
    r"montréal|calgary|edmonton|ottawa|winnipeg|halifax|glasgow|newcastle|cheltenham|stevenage|knutsford|rotterdam|"
    r"eindhoven|oslo|milano|pozzuoli|praha|gdynia|cluj|rotkreuz|schwalbach|costa rica|panama|taguig|putrajaya|petaling jaya|"
    # Workday career sites (2026-12-26): "Basel", "Petah-Tikva", "CRI-Sabana", "DUNDEE, GBR", "IT-FI-FLORENCE-..."
    r"basel|geneva|lausanne|petah[- ]tikva|herzliya|haifa|yokneam|jerusalem|dundee|aberdeen|moscow|queretaro|querétaro|"
    r"jeddah|frankfurt|hamburg|stuttgart|sorocaba|campinas|veghel|heredia|sabana)\b|^(?:SGP|POL|IND|CAN|GBR|DEU|FRA|MEX|BRA|CHN|JPN|IRL|NLD|ESP|ITA|ROU|PHL|MYS|CRI|ISR|CHE|ARG|COL|SAU|ARE|CZE|HUN|AUT|BEL|DNK|SWE|NOR|FIN|PRT|GRC|TUR|VNM|THA|IDN|KOR|TWN|HKG|AUS|NZL|ZAF|EGY)\s*-|,\s*(?:SGP|POL|IND|CAN|GBR|DEU|FRA|MEX|BRA|CHN|JPN|IRL|NLD|ESP|ITA|ROU|PHL|MYS|CRI|ISR|CHE|ARG|COL|SAU|ARE|CZE|HUN|AUT|BEL|DNK|SWE|NOR|FIN|PRT|GRC|TUR|VNM|THA|IDN|KOR|TWN|HKG|AUS|NZL|ZAF|EGY)\s*$|^(?!US-)[A-Z]{2}-[A-Z]{2}-[A-Z]|,\s*(ON|BC|QC|AB|NS|MB)\b",
    re.I,
)
US_HINT = re.compile(r"\b(us|usa|united states|u\.s\.)\b", re.I)
# "Panama City, FL", "Dublin, OH", "Newcastle, WA": a US state code after the city wins over a foreign name.
US_STATE = re.compile(
    r",\s*(?:AL|AK|AZ|AR|CA|CO|CT|DE|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|"
    r"OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY|DC|PR)\b")


def is_us(locations: list[str], title: str = "") -> bool:
    """True if any location is (or may be) in the US. Unknown location counts as US.

    Boards often put the city in the title ("Product Manager Intern - London, UK") and only
    "In-Office" in the location field, so a non-US place in the title also counts.
    """
    if title and NON_US.search(title) and not US_HINT.search(title):
        return False
    if not locations:
        return True
    return any(US_HINT.search(loc) or US_STATE.search(loc) or not NON_US.search(loc) for loc in locations)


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


_SEASONS = ("summer", "fall", "autumn", "winter", "spring")


@dataclass
class JobTypeRules:
    """Decide intern / new grad from the title alone (company boards and Workday have no type field)."""
    _intern: re.Pattern
    _new_grad: re.Pattern
    _seasons: set[str]          # allowed seasons, from preferences terms ("Summer 2027" -> summer)
    _years: set[str]            # allowed years ("2027")
    intern_enabled: bool
    new_grad_enabled: bool
    max_age_days: int

    @classmethod
    def from_config(cls, cfg: AppConfig) -> JobTypeRules:
        jt = cfg.preferences.job_types
        words = [w.lower() for t in jt.intern.terms for w in t.split()]
        return cls(
            _intern=re.compile(r"\b(?:" + "|".join(jt.intern.title_keywords) + r")\b", re.I),
            _new_grad=re.compile(r"\b(?:" + "|".join(jt.new_grad.title_keywords) + ")", re.I),
            _seasons={w for w in words if w in _SEASONS},
            _years={w for w in words if re.fullmatch(r"20\d\d", w)},
            intern_enabled=jt.intern.enabled, new_grad_enabled=jt.new_grad.enabled,
            max_age_days=jt.new_grad.max_posting_age_days,
        )

    def job_type(self, title: str) -> tuple[str | None, str | None]:
        """Return (job_type, drop_reason). job_type is intern | new_grad | None."""
        t = title.lower()
        if self._intern.search(t):
            if not self.intern_enabled:
                return None, "drop_term"
            seasons = {s for s in _SEASONS if re.search(rf"\b{s}\b", t)}
            years = set(re.findall(r"\b20\d\d\b", t))
            if seasons and not seasons & self._seasons:
                return None, "drop_term"
            if years and not years & self._years:
                return None, "drop_term"
            return "intern", None
        if self._new_grad.search(t):
            return ("new_grad", None) if self.new_grad_enabled else (None, "drop_term")
        return None, "drop_not_entry_level"
