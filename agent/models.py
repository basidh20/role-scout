from __future__ import annotations

from dataclasses import asdict, dataclass, field

SITE_NAMES = {"topjobs": "topjobs.lk", "xpress": "XpressJobs", "rooster": "Rooster", "itpro": "ITPro.lk"}

# How an application can be made. The agent does EMAIL, and SITE_FORM_OPEN on ITPro.lk.
APPLY_EMAIL = "EMAIL"
APPLY_LOGIN = "LOGIN"            # site needs an account login (XpressJobs)
APPLY_SITE_FORM = "SITE_FORM"    # web form protected by reCAPTCHA (topjobs, Rooster)
APPLY_SITE_FORM_OPEN = "SITE_FORM_OPEN"  # web form, no login and no reCAPTCHA (ITPro.lk)
APPLY_EXTERNAL = "EXTERNAL"      # company's own careers portal
APPLY_UNKNOWN = "UNKNOWN"

APPLY_LABELS = {
    APPLY_EMAIL: "Yes - agent emails your CV",
    APPLY_LOGIN: "No - needs login",
    APPLY_SITE_FORM: "No - site form with reCAPTCHA (no login)",
    APPLY_SITE_FORM_OPEN: "Yes - agent fills the ITPro.lk form",
    APPLY_EXTERNAL: "No - company website",
    APPLY_UNKNOWN: "No - check the ad",
}


@dataclass
class Job:
    site: str
    job_id: str
    title: str
    company: str
    url: str
    location: str = ""
    posted: str = ""
    closing: str = ""            # human readable closing date / "N days left"
    closing_iso: str = ""        # YYYY-MM-DD when known
    category: str = ""
    job_type: str = ""
    ref_no: str = ""
    description: str = ""
    description_source: str = ""  # "text", "ocr", "title only"
    ad_image_url: str = ""
    apply_method: str = APPLY_UNKNOWN
    apply_email: str = ""
    apply_note: str = ""
    expired: bool = False
    # filled by the matcher
    score: int = 0
    role: str = ""
    matched_skills: list[str] = field(default_factory=list)
    secondary_matches: list[str] = field(default_factory=list)
    other_skills: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    # when the ad page was last opened (search reuses these details for a week instead of re-opening it)
    details_at: str = ""
    # one-line fit check against the CV facts sheet (Gemini), e.g. fit="High", fit_reason="..."
    fit: str = ""
    fit_reason: str = ""

    @property
    def key(self) -> str:
        return f"{self.site}:{self.job_id}"

    @property
    def site_name(self) -> str:
        return SITE_NAMES.get(self.site, self.site)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Job":
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in d.items() if k in known})
