################################################################################
# tests/hosts/NHxxLO_xxxx/test_index_corrections.py: the NHxxLO_xxxx correction script.
################################################################################
"""Run scripts/corrections/NHxxLO_xxxx.py in --check mode against the holdings.

This runs the volumes that exercise the special cases: NHJULO_1001 (the row out of
order), NHPCLO_1001 (M 7) and NHPELO_2001 (the names cut short). It skips if the
metadata tree lacks the New Horizons LORRI collection.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

import tests.archive_support as support

pytestmark = pytest.mark.requires_archive

SCRIPT = Path(__file__).parents[3] / 'scripts' / 'corrections' / 'NHxxLO_xxxx.py'


#===============================================================================
def test_nhxxlo_corrections_check(tmp_path: Path) -> None:
    """The corrections apply and pass the script's gates, in the expected numbers."""
    tree = Path(support.metadata_tree()) / 'NHxxLO_xxxx'
    if not tree.is_dir():
        pytest.skip(f'{tree} is not in the metadata tree')
    src = str(Path(__file__).parents[3] / 'src')
    env = {**os.environ, 'PYTHONPATH': src + os.pathsep + os.environ.get('PYTHONPATH', '')}
    result = subprocess.run([sys.executable, str(SCRIPT), str(tree), str(tmp_path),
                             '--volumes', 'NHJULO_1001', 'NHPCLO_1001', 'NHPELO_2001',
                             '--check'],
                            capture_output=True, text=True, env=env, check=False)
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        'NHJULO_1001: index reordered, index PRODUCT_CREATION_TIME 1119, '
        + _supplement(1119, 550, 0, sequence=False),
        'NHPCLO_1001: index PRODUCT_CREATION_TIME 991, index TARGET_NAME 53, '
        + _supplement(991, 206, 0, sequence=True),
        'NHPELO_2001: index PRODUCT_CREATION_TIME 6812, index TARGET_NAME 216, '
        + _supplement(6812, 6, 6, sequence=False),
        '--check: nothing written',
    ]
    assert list(tmp_path.iterdir()) == []


#===============================================================================
def _supplement(rows: int, targetless: int, quaternions: int, *, sequence: bool) -> str:
    """The script's report of a volume's supplement changes, its columns in order."""
    target = [f'{v}_{c}' for v in ('SC_TARGET_POSITION_VECTOR', 'SC_TARGET_VELOCITY_VECTOR')
              for c in 'XYZ']
    target += ['SOLAR_DISTANCE', 'TARGET_CENTER_DISTANCE']
    target += [f'{v}_{c}' for v in ('TARGET_SUN_POSITION_VECTOR', 'TARGET_SUN_VELOCITY_VECTOR')
               for c in 'XYZ']
    counts = {'EXPOSURE_DURATION': rows}
    counts |= {f'SC_EARTH_VELOCITY_VECTOR_{c}': rows for c in 'XYZ'}
    counts |= {column: targetless for column in target if targetless > 0}
    counts |= {f'QUATERNION_{n}': quaternions for n in range(1, 5) if quaternions > 0}
    if sequence:
        counts['SEQUENCE_ID'] = rows
    return ', '.join(f'supplemental {column} {n}' for column, n in sorted(counts.items()))
