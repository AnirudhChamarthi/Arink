"""The web UI keeps copies of the generated contract files. Stale copies hide contract drift from its tests."""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
GENERATED = ROOT / "riskbot" / "contract" / "generated"
WEB = ROOT / "web" / "src" / "mocks"


@pytest.mark.skipif(not WEB.exists(), reason="web UI not present")
@pytest.mark.parametrize("sub", ["fixtures", "schema"])
def test_web_copies_match_the_generated_contract(sub: str) -> None:
    def load(folder: Path) -> dict[str, str]:
        return {p.name: p.read_text(encoding="utf-8") for p in folder.glob("*.json")}

    source, copy = load(GENERATED / sub), load(WEB / sub)
    stale = sorted(n for n in source.keys() | copy.keys() if source.get(n) != copy.get(n))
    assert source
    assert not stale, f"run `npm run sync:fixtures` in web/; out of date: {stale}"
