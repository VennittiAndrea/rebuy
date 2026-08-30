"""The lab has no package layout, so put each step's directory on the path."""

import os
import sys

_SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")
for _step in ("filtering", "search_parsing", "json_parsing", "scraping", "notifications"):
    sys.path.insert(0, os.path.join(_SRC, _step))
