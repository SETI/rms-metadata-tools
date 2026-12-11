################################################################################
# tests/hosts/GO_0xxx/test_index_corrections.py: the GO_0xxx correction script.
################################################################################
"""Run scripts/corrections/GO_0xxx.py in --check mode against the holdings."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

import tests.archive_support as support

pytestmark = pytest.mark.requires_archive

SCRIPT = Path(__file__).parents[3] / 'scripts' / 'corrections' / 'GO_0xxx.py'


#===============================================================================
def test_go_corrections_check(tmp_path: Path) -> None:
    """Every correction applies and passes the script's gates on the current holdings."""
    tree = os.path.join(support.metadata_tree(), 'GO_0xxx')
    src = str(Path(__file__).parents[3] / 'src')
    env = {**os.environ, 'PYTHONPATH': src + os.pathsep + os.environ.get('PYTHONPATH', '')}
    result = subprocess.run([sys.executable, str(SCRIPT), tree, str(tmp_path), '--check'],
                            capture_output=True, text=True, env=env, check=False)
    assert result.returncode == 0, result.stderr
    assert 'GO_0999: 14672 rows still match their volumes' in result.stdout
    assert 'counts match the volumes and the expected numbers' in result.stdout
    assert list(tmp_path.iterdir()) == []
