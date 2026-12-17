################################################################################
# tests/hosts/COUVIS_0xxx/test_index_corrections.py: the COUVIS_0xxx correction script.
################################################################################
"""Run scripts/corrections/COUVIS_0xxx.py in --check mode against the holdings.

The whole collection takes two minutes, so this runs the volumes that exercise the
special cases: COUVIS_0001 (a supplement out of step), COUVIS_0006 (one in step) and
COUVIS_0043 (the six clock counts). It skips if the metadata tree lacks the collection.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

import tests.archive_support as support

pytestmark = pytest.mark.requires_archive

SCRIPT = Path(__file__).parents[3] / 'scripts' / 'corrections' / 'COUVIS_0xxx.py'


#===============================================================================
def test_couvis_corrections_check(tmp_path: Path) -> None:
    """The corrections apply and pass the script's gates, in the expected numbers."""
    tree = Path(support.metadata_tree()) / 'COUVIS_0xxx'
    if not tree.is_dir():
        pytest.skip(f'{tree} is not in the metadata tree')
    src = str(Path(__file__).parents[3] / 'src')
    env = {**os.environ, 'PYTHONPATH': src + os.pathsep + os.environ.get('PYTHONPATH', '')}
    result = subprocess.run([sys.executable, str(SCRIPT), str(tree), str(tmp_path),
                             '--volumes', 'COUVIS_0001', 'COUVIS_0006', 'COUVIS_0043', '--check'],
                            capture_output=True, text=True, env=env, check=False)
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        'COUVIS_0001: index label, supplement reordered',
        'COUVIS_0006: index label',
        'COUVIS_0043: index label, supplement reordered, '
        'index SPACECRAFT_CLOCK_START_COUNT 6',
        '--check: nothing written',
    ]
    assert list(tmp_path.iterdir()) == []
