################################################################################
# tests/hosts/COVIMS_0xxx/test_index_corrections.py: the COVIMS_0xxx correction script.
################################################################################
"""Run scripts/corrections/COVIMS_0xxx.py in --check mode against the holdings.

The whole collection takes ten minutes, so this runs the volumes that exercise the
special cases: COVIMS_0003 (a supplement out of step) and COVIMS_0017 (the two clock
counts). It skips if the metadata tree lacks the collection.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

import tests.archive_support as support

pytestmark = pytest.mark.requires_archive

SCRIPT = Path(__file__).parents[3] / 'scripts' / 'corrections' / 'COVIMS_0xxx.py'


#===============================================================================
def test_covims_corrections_check(tmp_path: Path) -> None:
    """The corrections apply and pass the script's gates, in the expected numbers."""
    tree = Path(support.metadata_tree()) / 'COVIMS_0xxx'
    if not tree.is_dir():
        pytest.skip(f'{tree} is not in the metadata tree')
    src = str(Path(__file__).parents[3] / 'src')
    env = {**os.environ, 'PYTHONPATH': src + os.pathsep + os.environ.get('PYTHONPATH', '')}
    result = subprocess.run([sys.executable, str(SCRIPT), str(tree), str(tmp_path),
                             '--volumes', 'COVIMS_0003', 'COVIMS_0017', '--check'],
                            capture_output=True, text=True, env=env, check=False)
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        'COVIMS_0003: supplement reordered, supplement MISSION_PHASE_NAME 45623',
        'COVIMS_0017: index SPACECRAFT_CLOCK_START_COUNT 2, supplement MISSION_PHASE_NAME 1912',
        '--check: nothing written',
    ]
    assert list(tmp_path.iterdir()) == []
