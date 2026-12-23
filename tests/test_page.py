"""웹페이지: 검색하는 모든 공항에 도시 그림이 있어야 함."""
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).parent.parent


def test_every_airport_has_a_picture():
    page = (ROOT / "docs/index.html").read_text(encoding="utf-8")
    drawn = set(re.findall(r"^  ([A-Z]{3}): \['#", page, re.M)) | set(re.findall(r"^ART\.([A-Z]{3}) =", page, re.M))
    airports = set(yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))["airports"])
    assert airports <= drawn, f"docs/index.html 의 ART 에 그림이 없는 공항: {sorted(airports - drawn)}"
