"""The Arkham simulator's golden reports (see tests/sim_golden.py)."""

import json

from tests import sim_golden


def test_reports_match_the_golden_fingerprints():
    expected = json.loads(sim_golden.REPORTS.read_text())
    got = {name: sim_golden.fingerprint(r) for name, r in sim_golden.reports().items()}
    changed = sorted(k for k in expected if got.get(k) != expected[k])
    assert not changed, (f"Simulator reports changed for {', '.join(changed)}. If that's intended, regenerate "
                         "with `python -m tests.sim_golden` and say why in the commit.")
    assert set(got) == set(expected)
