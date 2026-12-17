################################################################################
# tests/hosts/VGISS_xxxx/test_index_corrections.py: the VGISS_xxxx correction script.
################################################################################
"""Run scripts/corrections/VGISS_xxxx.py in --check mode against the holdings.

This runs the volumes that exercise the special cases: VGISS_5107 (the plaque images'
exposures and starts), VGISS_6101 (the times of item 2), VGISS_6212 (C4388816's lost time) and
VGISS_8210 (UNKNOWN). It skips if the metadata tree lacks any of them.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

import tests.archive_support as support

pytestmark = pytest.mark.requires_archive

SCRIPT = Path(__file__).parents[3] / 'scripts' / 'corrections' / 'VGISS_xxxx.py'


#===============================================================================
def test_vgiss_corrections_check(tmp_path: Path) -> None:
    """The corrections apply and pass the script's gates, in the expected numbers."""
    tree = Path(support.metadata_tree())
    volumes = ['VGISS_5107', 'VGISS_6101', 'VGISS_6212', 'VGISS_8210']
    missing = [v for v in volumes if not (tree / f'{v[:7]}xxx' / v).is_dir()]
    if len(missing) > 0:
        pytest.skip(f'{tree} lacks {missing}')
    src = str(Path(__file__).parents[3] / 'src')
    env = {**os.environ, 'PYTHONPATH': src + os.pathsep + os.environ.get('PYTHONPATH', '')}
    result = subprocess.run([sys.executable, str(SCRIPT), str(tree), str(tmp_path),
                             '--volumes', *volumes, '--check'],
                            capture_output=True, text=True, env=env, check=False)
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        'VGISS_5107: raw EXPOSURE_DURATION 11, supplemental SPACECRAFT_CLOCK_START_COUNT 11, '
        'supplemental START_TIME 11',
        'VGISS_6101: raw IMAGE_ID 9, raw IMAGE_TIME 9, supplemental START_TIME 9, '
        'supplemental STOP_TIME 9',
        'VGISS_6212: raw IMAGE_TIME 1',
        'VGISS_8210: raw EARTH_RECEIVED_TIME 18, raw IMAGE_ID 149',
        '--check: nothing written',
    ]
    assert list(tmp_path.iterdir()) == []
