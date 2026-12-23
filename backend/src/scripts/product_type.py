"""
A product's type, guessed from its title with the keywords the catalog was built
from. Used to score results and as a diagnostic for the alert threshold.
"""

import re

from download_products import KEYWORDS

#Earliest mention wins, with longer keywords breaking ties. Listing titles put
#the head noun before the compatibility blurb, so "longest match" would type
#an organizing tray as a refrigerator on the strength of "fits your
#refrigerator". Still approximate: accessories inherit the appliance they
#attach to.
_TYPE_RE = [(t, re.compile(r"\b" + re.escape(t) + r"\b", re.I)) for t in set(KEYWORDS)]


def product_type(title):
    title = title or ""
    best = None
    for t, rx in _TYPE_RE:
        m = rx.search(title)
        if m:
            key = (m.start(), -len(t))
            if best is None or key < best[0]:
                best = (key, t)
    return best[1] if best else None
