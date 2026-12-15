################################################################################
# tests/hosts/COISS_xxxx/test_index_corrections.py: the COISS_xxxx correction script.
################################################################################
"""Run scripts/corrections/COISS_xxxx.py in --check mode against the holdings.

The whole archive takes several minutes, so these run the volumes that exercise the
special cases: COISS_1001 (the early cruise of items 2 and 3, the disabled frames of
item 9, and question 5's time), COISS_2014 (item 16), and COISS_2115 (item 15's bare
label, and item 1's longest run of short clock counts). Every volume changes its mission
phases.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

import tests.archive_support as support
from metadata_tools.index_support.correct import FixedTable

pytestmark = pytest.mark.requires_archive

SCRIPT = Path(__file__).parents[3] / 'scripts' / 'corrections' / 'COISS_xxxx.py'


#===============================================================================
def _run(tmp_path: Path, *volumes: str) -> subprocess.CompletedProcess[str]:
    """Run the script on some volumes, writing nothing."""
    src = str(Path(__file__).parents[3] / 'src')
    env = {**os.environ, 'PYTHONPATH': src + os.pathsep + os.environ.get('PYTHONPATH', '')}
    return subprocess.run([sys.executable, str(SCRIPT), support.metadata_tree(),
                           str(tmp_path), '--volumes', *volumes, '--check'],
                          capture_output=True, text=True, env=env, check=False)


#===============================================================================
def test_coiss_corrections_check(tmp_path: Path) -> None:
    """The corrections apply and pass the script's gates, in the expected numbers."""
    result = _run(tmp_path, 'COISS_1001', 'COISS_2014', 'COISS_2115')
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        'COISS_1001: CENTER_LATITUDE 1196, CENTER_LONGITUDE 1196, EMISSION_ANGLE 1196, '
        'IMAGE_MID_TIME 159, IMAGE_TIME 1, INCIDENCE_ANGLE 1196, INST_CMPRS_PARAM 29, '
        'MINIMUM_RING_RADIUS 2968, MISSION_PHASE_NAME 4285, '
        'SPACECRAFT_CLOCK_START_COUNT 585, START_TIME 470, STOP_TIME 1',
        'COISS_2014: CENTER_LONGITUDE 53, INST_CMPRS_PARAM 314, INST_CMPRS_RATIO 3, '
        'MINIMUM_RING_RADIUS 1172, MISSION_PHASE_NAME 3897',
        'COISS_2115: IMAGE_OBSERVATION_TYPE 1, MISSION_PHASE_NAME 4184, '
        'SPACECRAFT_CLOCK_START_COUNT 669, SPACECRAFT_CLOCK_STOP_COUNT 639',
        '--check: nothing written',
    ]
    assert list(tmp_path.iterdir()) == []


#===============================================================================
def test_coiss_corrections_ring_radii(tmp_path: Path) -> None:
    """Item 6: the -0.001 minimum ring radii, as written, of each kind."""
    src = str(Path(__file__).parents[3] / 'src')
    env = {**os.environ, 'PYTHONPATH': src + os.pathsep + os.environ.get('PYTHONPATH', '')}
    result = subprocess.run([sys.executable, str(SCRIPT), support.metadata_tree(),
                             str(tmp_path), '--volumes', 'COISS_2014'],
                            capture_output=True, text=True, env=env, check=False)
    assert result.returncode == 0, result.stderr
    table = FixedTable.read(tmp_path / 'COISS_2xxx' / 'COISS_2014' / 'COISS_2014_index.lbl',
                            key_columns=('FILE_NAME',))
    rows = table.key_map()
    radii = {name: table.field(rows[(name,)], 'MINIMUM_RING_RADIUS')[0]
             for name in ('W1498968386_1.IMG', 'W1499219301_4.IMG', 'W1500341465_1.IMG',
                          'W1498874330_1.IMG')}
    assert radii == {
        'W1498968386_1.IMG': '0',          # the center in the frame
        'W1499219301_4.IMG': '0',          # no pointing; the index's PLANET_CENTER in it
        'W1500341465_1.IMG': '2601.3712',  # the center just outside: the edge's minimum
        'W1498874330_1.IMG': '40253.599',  # never -0.001: unchanged
    }
    assert all(table.field(i, 'MINIMUM_RING_RADIUS')[0] != '-0.001'
               for i in range(len(table.rows)))


#===============================================================================
def test_coiss_corrections_refuse_a_corrected_table(tmp_path: Path) -> None:
    """A table that no longer matches its pinned checksum is refused, not corrected
    twice: item 12's permutation cannot be recognized once applied."""
    source = Path(support.metadata_tree()) / 'COISS_2xxx' / 'COISS_2108'
    tree = tmp_path / 'metadata' / 'COISS_2xxx' / 'COISS_2108'
    tree.mkdir(parents=True)
    for suffix in ('.lbl', '.tab'):
        data = (source / f'COISS_2108_index{suffix}').read_bytes()
        if suffix == '.tab':
            data = data.replace(b'SUM4', b'FULL', 1)
        (tree / f'COISS_2108_index{suffix}').write_bytes(data)
    template = Path(support.metadata_tree()) / 'COISS_2xxx' / 'COISS_2114'
    (tmp_path / 'metadata' / 'COISS_2xxx' / 'COISS_2114').symlink_to(template)

    src = str(Path(__file__).parents[3] / 'src')
    env = {**os.environ, 'PYTHONPATH': src + os.pathsep + os.environ.get('PYTHONPATH', '')}
    result = subprocess.run([sys.executable, str(SCRIPT), str(tmp_path / 'metadata'),
                             str(tmp_path / 'out'), '--volumes', 'COISS_2108', '--check'],
                            capture_output=True, text=True, env=env, check=False)
    assert result.returncode != 0
    assert 'is not the table these corrections were written for' in result.stderr
