"""Allowlisted presentation variants; only explicit approved contracts opt into them."""

from typing import Literal

from pydantic import Field

from app.schemas import StrictModel


class Presentation(StrictModel):
    version: Literal["presentation-v1"] = "presentation-v1"
    style: Literal["editorial", "service", "product", "playful"]
    typography: Literal["humanist", "serif", "geometric"]
    density: Literal["comfortable", "compact"] = "comfortable"
    rationale: str = Field(min_length=15, max_length=240)


STYLES = {
    "editorial": """
body{background:#fcfcfa}.hero{background:transparent!important;border:0;border-bottom:3px solid var(--accent);
border-radius:0;padding:36px 0}.hero h1{max-width:20ch;font-size:clamp(32px,5vw,60px);letter-spacing:-1.5px}
.hero .eyebrow{display:none}.panel,.card,.stat,.table-wrap{border-radius:4px;box-shadow:none}
.stats{border-bottom:1px solid #d6d9df;padding-bottom:24px}.stat{background:transparent}
aside{background:#fff;color:#202b39;border-right:1px solid #d6d9df}.brand,nav a{color:inherit}
nav a[aria-current=page]{color:var(--accent);background:#f0f1f2}header .pill{display:none}
""",
    "service": """
.hero{background:var(--nav);color:#fff;border-radius:24px 24px 8px 8px;padding:38px}
.hero h1{font-size:clamp(30px,4vw,46px);max-width:22ch}.hero p{color:#f0f4f9;max-width:65ch}
.hero .eyebrow{display:none}.card{border-top:4px solid var(--accent)}
.stat{border-left:4px solid var(--accent);border-radius:6px}.panel{box-shadow:none}
button{min-height:42px}label{line-height:1.5}header .pill{display:none}
""",
    "product": """
.hero{background:transparent;border:0;padding:18px 0 30px}.hero .eyebrow{display:none}
.hero h1{font-size:clamp(30px,4vw,44px);max-width:24ch}.stats{gap:12px}
.stat{border-radius:8px;padding:22px}.panel,.card{border-radius:12px;box-shadow:none}
.table-wrap{border-radius:8px}header .pill{display:none}.lane{background:#edf0f5}
""",
    "playful": """
.hero{border-radius:32px 8px 32px 8px;background:var(--soft);border:2px solid var(--accent)}
.hero h1{font-size:clamp(32px,5vw,54px);max-width:21ch;letter-spacing:-1px}.hero .eyebrow{display:none}
.card,.panel{border-radius:22px 8px 22px 8px;box-shadow:3px 4px 0 #172b4510}
.stat{border-radius:18px;background:#fff;border-bottom:4px solid var(--accent)}
button{border-radius:20px}header .pill{display:none}
""",
}
FONTS = {"humanist": "'Segoe UI',Tahoma,sans-serif", "serif": "Georgia,'Times New Roman',serif",
         "geometric": "'Trebuchet MS',Arial,sans-serif"}


def presentation_css(spec):
    font = FONTS[spec.typography]
    compact = "th,td{padding:10px 13px}.card,.panel{padding:18px}.lane .card{padding:13px}" if spec.density == "compact" else ""
    return ("/* Reviewed presentation-v1: " + spec.style + " */\nbody{font-family:" + font + ";line-height:1.55}"
            + STYLES[spec.style] + compact + """
:focus-visible{outline:3px solid var(--accent);outline-offset:3px}
.hero p{max-width:72ch}nav a{min-height:40px}button,input,select,textarea{font:inherit}
@media(max-width:820px){.hero{padding:25px}.hero h1{font-size:32px}.stats{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(prefers-reduced-motion:reduce){*,*::before,*::after{animation:none!important;transition:none!important;scroll-behavior:auto!important}}
""")
