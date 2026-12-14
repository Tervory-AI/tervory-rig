"""R5: the phone room view on emulated iPhone (Quick Look USDZ at real size) and Android (WebXR request)."""
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_room_view_on_emulated_iphone_and_android():
    result = subprocess.run(['node', str(ROOT / 'tests/rig_ar_emulated_browser.mjs')], cwd=ROOT,
                            capture_output=True, text=True, timeout=180)
    assert result.returncode == 0, result.stdout + result.stderr
    assert 'AR_EMULATED ' in result.stdout
