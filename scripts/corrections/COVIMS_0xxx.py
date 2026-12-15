################################################################################
# scripts/corrections/COVIMS_0xxx.py - Correct the Cassini VIMS index tables.
################################################################################
"""Correct the Cassini VIMS index tables, COVIMS_0001 to COVIMS_0094 and COVIMS_0999.

Applies SETI/rms-data-projects#257, as settled in the answers on the issue, to each
volume's ``COVIMS_nnnn_index.tab`` and ``COVIMS_nnnn_supplemental_index.tab`` and to the
cumulative COVIMS_0999.

Corrections:

- **Item 1.** Each supplement is put in the row order of its index, so that row *i* of
  each table describes the same product. The index names a product by ``PATH_NAME`` and
  ``FILE_NAME`` (the cube); the supplement by ``FILE_SPECIFICATION_NAME`` (its label),
  which is the same path without the leading slash and with ``.lbl`` for ``.qub``.
- **The two COVIMS_0017 clock counts** (the comment on the issue). Their tick fields,
  971 and 973, are above the clock's 255; the ticks are carried into the seconds, giving
  ``1550584850.203`` and ``1551973668.205``, which the supplement's native times
  confirm.
- **Mission phases** (the answer on the issue). The supplement's ``MISSION_PHASE_NAME``
  is the phase of the index's ``START_TIME`` by the rule of
  SETI/rms-data-projects#133, which OPUS uses and the Cassini ISS corrections follow, and
  its DESCRIPTION says so.

Every table is checked before it is written: the index may change only in the two clock
counts and the supplement only in its phases, no row may be added or removed, no byte
between fields may change, the index's rows may not move, both tables must then name the
same product in every row, and each cumulative table must still match its volumes
wherever it did before. Only the tables that change are written.

Usage::

    python scripts/corrections/COVIMS_0xxx.py METADATA OUTPUT [--volumes V ...] [--check]

where METADATA is the COVIMS_0xxx directory of the metadata tree. The corrected tables
are written to OUTPUT/COVIMS_nnnn/. With ``--check``, nothing is written and only the
counts are reported.
"""
import argparse
import datetime as dt
import re
import textwrap
from collections import Counter
from pathlib import Path

from metadata_tools.index_support.correct import (
    FixedTable,
    LabelEdit,
    ValueCorrection,
    apply_value_corrections,
    compare_tables,
    reorder_rows,
)

CUMULATIVE = 'COVIMS_0999'
INDEX_KEY = ('PATH_NAME', 'FILE_NAME')
SUPPLEMENT_KEY = ('FILE_SPECIFICATION_NAME',)

# The two clock counts, by (volume, PATH_NAME, FILE_NAME).
CLOCKS = [
    ('COVIMS_0017', '/data/2007050T121025_2007050T142455', 'v1550584847_3.qub',
     '1550584847.971', '1550584850.203'),
    ('COVIMS_0017', '/data/2007066T123824_2007066T204556', 'v1551973665_3.qub',
     '1551973665.973', '1551973668.205'),
]
REASON_CLOCK = '257: the tick field carried into the seconds'

# The mission phase of a start time, by the rule of SETI/rms-data-projects#133 used by
# OPUS: the first of these ranges that contains the date, each from its first day up to,
# not including, its last. The same table is in COISS_xxxx.py.
PHASES = [
    ('VENUS 1 ENCOUNTER',        '1998-116', '1998-117'),
    ('VENUS 2 ENCOUNTER',        '1999-175', '1999-176'),
    ('EARTH ENCOUNTER',          '1999-230', '1999-231'),
    ('JUPITER ENCOUNTER',        '2000-365', '2000-366'),
    ('PHOEBE ENCOUNTER',         '2004-163', '2004-164'),
    ('SATURN ORBIT INSERTION',   '2004-183', '2004-184'),
    ('TITAN A ENCOUNTER',        '2004-300', '2004-301'),
    ('TITAN B ENCOUNTER',        '2004-348', '2004-349'),
    ('INTERPLANETARY CRUISE',    '1997-001', '1999-312'),
    ('OUTER CRUISE',             '1999-312', '2002-189'),
    ('SCIENCE CRUISE',           '2002-189', '2004-012'),
    ('APPROACH SCIENCE',         '2004-012', '2004-163'),
    ('TOUR PRE-HUYGENS',         '2004-163', '2004-359'),
    ('HUYGENS PROBE SEPARATION', '2004-359', '2004-360'),
    ('HUYGENS DESCENT',          '2004-360', '2005-014'),
    ('TITAN C HUYGENS',          '2005-014', '2005-015'),
    ('TOUR (PRIME MISSION)',     '2005-015', '2008-183'),
    ('EQUINOX MISSION (XM)',     '2008-183', '2010-273'),
    ('SOLSTICE MISSION (XXM)',   '2010-273', '2020-001'),
]
REASON_PHASE = '257: the phase of the START_TIME, by the rule of #133'
PHASE_DESCRIPTION = (
    'Indicator of the phase of the mission of which this data is a part, from the date '
    "of the index's START_TIME. A one-day encounter or event, such as JUPITER ENCOUNTER "
    'or SATURN ORBIT INSERTION, takes its own day; every other date takes the cruise '
    'phase or mission period that contains it.')

# The numbers of rows that change, over COVIMS_0999; each must equal the sum over the
# volumes. The phases are the answer's count.
EXPECTED = {'index': {'SPACECRAFT_CLOCK_START_COUNT': 2},
            'supplement': {'MISSION_PHASE_NAME': 460203}}

# The tables whose supplement is out of step with the index, as the issue lists them.
OUT_OF_STEP = {'COVIMS_0003', 'COVIMS_0012', 'COVIMS_0022', 'COVIMS_0023', 'COVIMS_0029',
               'COVIMS_0032', 'COVIMS_0054', 'COVIMS_0057', 'COVIMS_0058', 'COVIMS_0061',
               'COVIMS_0062', 'COVIMS_0069', 'COVIMS_0070', 'COVIMS_0074', 'COVIMS_0076',
               'COVIMS_0077', 'COVIMS_0082', 'COVIMS_0083', 'COVIMS_0085', 'COVIMS_0088',
               'COVIMS_0089', 'COVIMS_0091', 'COVIMS_0092', 'COVIMS_0093', CUMULATIVE}


#===============================================================================
def main() -> None:
    """Correct the selected volumes and the cumulative, check them, and write them."""
    parser = argparse.ArgumentParser(description=__doc__.partition('\n')[0])
    parser.add_argument('metadata', type=Path, help='the metadata COVIMS_0xxx directory')
    parser.add_argument('output', type=Path, help='where to write the corrections')
    parser.add_argument('--volumes', nargs='+', help='volumes to correct (default: all)')
    parser.add_argument('--check', action='store_true', help='report only; write nothing')
    args = parser.parse_args()
    if args.output.resolve().is_relative_to(args.metadata.resolve()):
        parser.error('the output directory must not be in the metadata directory')

    found = sorted(p.name for p in args.metadata.glob('COVIMS_[0-9][0-9][0-9][0-9]'))
    volumes = args.volumes or found
    unknown = sorted(set(volumes) - set(found))
    if len(unknown) > 0:
        parser.error(f'not in the metadata directory: {unknown}')
    if CUMULATIVE in volumes and set(volumes) != set(found):
        # The cumulative is checked against every volume, so it needs them all.
        parser.error(f'{CUMULATIVE} can be corrected only with every volume; '
                     'omit --volumes')

    corrected: dict[str, tuple[FixedTable, FixedTable]] = {}
    totals: dict[str, Counter[str]] = {'index': Counter(), 'supplement': Counter()}
    reordered = set()
    for volume in [v for v in volumes if v != CUMULATIVE] + \
            [v for v in volumes if v == CUMULATIVE]:
        index, supplement, changes, moved = correct(args.metadata, volume)
        corrected[volume] = (index, supplement)
        if moved:
            reordered.add(volume)
        _report(volume, changes, moved)
        if volume == CUMULATIVE:
            check_cumulative(args.metadata, corrected)
            if args.volumes is None:
                _check_counts(changes, totals)
        else:
            for kind in totals:
                totals[kind].update(changes[kind])

    if reordered != OUT_OF_STEP & set(volumes):
        raise ValueError(f'reordered {sorted(reordered)}; the issue lists '
                         f'{sorted(OUT_OF_STEP & set(volumes))}')

    if args.check:
        print('--check: nothing written')
        return
    for volume, (index, supplement) in corrected.items():
        directory = args.output / volume
        for table, name in ((index, 'index'), (supplement, 'supplemental_index')):
            original = FixedTable.read(args.metadata / volume / f'{volume}_{name}.lbl',
                                       key_columns=table.key_columns)
            if table.label != original.label or table.rows != original.rows:
                directory.mkdir(parents=True, exist_ok=True)
                table.write(directory / f'{volume}_{name}.lbl')
                print(f'wrote {directory / f"{volume}_{name}.lbl"}')


#===============================================================================
def correct(metadata: Path, volume: str) -> tuple[FixedTable, FixedTable,
                                                  dict[str, Counter[str]], bool]:
    """Correct one volume's index and supplement and check them.

    Parameters:
        metadata: The metadata COVIMS_0xxx directory.
        volume: The volume ID, or COVIMS_0999.

    Returns:
        The corrected index and supplement, the number of rows changed in each column of
        each, and whether the supplement's rows were reordered.

    Raises:
        ValueError: If a correction cannot be made as named, or the result fails a check.
    """
    cumulative = volume == CUMULATIVE
    index_key = (('VOLUME_ID',) if cumulative else ()) + INDEX_KEY
    supplement_key = (('VOLUME_ID',) if cumulative else ()) + SUPPLEMENT_KEY
    index_path = metadata / volume / f'{volume}_index.lbl'
    supplement_path = metadata / volume / f'{volume}_supplemental_index.lbl'
    index_before = FixedTable.read(index_path, key_columns=index_key)
    supplement_before = FixedTable.read(supplement_path, key_columns=supplement_key)
    index = FixedTable.read(index_path, key_columns=index_key)
    supplement = FixedTable.read(supplement_path, key_columns=supplement_key)

    # Item 1
    order = [_supplement_key(index, i, cumulative) for i in range(len(index.rows))]
    moved = reorder_rows(supplement, order) > 0

    # The clock counts
    keys = set(index.keys())
    corrections = []
    for (clock_volume, path, name, old, new) in CLOCKS:
        key = (clock_volume, path, name) if cumulative else (path, name)
        if key not in keys:
            if volume in (clock_volume, CUMULATIVE):
                raise ValueError(f'{volume}: no row for {path} {name}')
            continue
        corrections.append(ValueCorrection(key=key, column='SPACECRAFT_CLOCK_START_COUNT',
                                           old=old, new=new, reason=REASON_CLOCK,
                                           volume=clock_volume))
    apply_value_corrections(index, corrections)

    # The phases
    supplement.edit_label([LabelEdit('DESCRIPTION', 'set', column='MISSION_PHASE_NAME',
                                     value=_wrapped(supplement.label, 'MISSION_PHASE_NAME',
                                                    PHASE_DESCRIPTION))])
    phases = []
    for i in range(len(index.rows)):
        new = _phase(index.field(i, 'START_TIME')[0], index.key(i))
        old = supplement.field(i, 'MISSION_PHASE_NAME')[0]
        if new != old:
            phases.append(ValueCorrection(key=supplement.key(i), column='MISSION_PHASE_NAME',
                                          old=old, new=new, reason=REASON_PHASE))
    apply_value_corrections(supplement, phases)

    changes = {'index': _check(volume, 'index', index_before, index,
                               {'SPACECRAFT_CLOCK_START_COUNT'}, may_move=False),
               'supplement': _check(volume, 'supplement', supplement_before, supplement,
                                    {'MISSION_PHASE_NAME'}, may_move=True)}
    for i in range(len(index.rows)):
        if _supplement_key(index, i, cumulative) != supplement.key(i):
            raise ValueError(f'{volume}: row {i + 1} of the index and the supplement name '
                             f'different products')
    return index, supplement, changes, moved


#===============================================================================
def _supplement_key(index: FixedTable, i: int, cumulative: bool) -> tuple[str, ...]:
    """The supplement's key for row `i` of the index.

    ``/data/2001085T030039_2001085T035224`` and ``v1364267566_1.qub`` become
    ``data/2001085T030039_2001085T035224/v1364267566_1.lbl``.
    """
    path = index.field(i, 'PATH_NAME')[0]
    name = index.field(i, 'FILE_NAME')[0]
    if not path.startswith('/') or not name.endswith('.qub'):
        raise ValueError(f'row {i + 1} of the index names {path} {name}')
    spec = path[1:] + '/' + name.removesuffix('.qub') + '.lbl'
    return (index.field(i, 'VOLUME_ID')[0], spec) if cumulative else (spec,)


#===============================================================================
def _phase(start: str, key: tuple[str, ...]) -> str:
    """The mission phase of a START_TIME, such as 2006-04-09T14:38:41.766 or
    2001-085T03:00:39.583Z."""
    if re.fullmatch(r'\d{4}-\d{3}T[\d:.]+Z?', start):
        day = start[:8]
    elif re.fullmatch(r'\d{4}-\d{2}-\d{2}T[\d:.]+Z?', start):
        day = dt.date.fromisoformat(start[:10]).strftime('%Y-%j')
    else:
        raise ValueError(f'{key}: START_TIME {start!r} is not a time')
    for name, first, end in PHASES:
        if first <= day < end:
            return name
    raise ValueError(f'{key}: {day} is in no mission phase')


#===============================================================================
def _check(volume: str, kind: str, before: FixedTable, after: FixedTable,
           allowed: set[str], *, may_move: bool) -> Counter[str]:
    """Check one corrected table against the original.

    Returns:
        The number of rows changed in each column.

    Raises:
        ValueError: If a column outside `allowed` changed, a row was added or removed,
            a byte between fields changed, or a row moved where none may.
    """
    changes = compare_tables(before, after)
    problems = []
    if changes.outside != 0:
        problems.append(f'{changes.outside} rows changed between fields')
    if changes.added or changes.removed:
        problems.append('rows were added or removed')
    if changes.moved and not may_move:
        problems.append('rows moved')
    extra = sorted(set(changes.fields) - allowed)
    if len(extra) > 0:
        problems.append(f'unexpected columns changed: {extra}')
    if len(problems) > 0:
        raise ValueError(f'{volume} {kind}: ' + '; '.join(problems))
    return changes.fields


#===============================================================================
def check_cumulative(metadata: Path,
                     corrected: dict[str, tuple[FixedTable, FixedTable]]) -> None:
    """Check that each cumulative table still matches each corrected volume.

    Every cumulative row that was identical to its volume's row before must be identical
    after.

    Raises:
        ValueError: If a row that matched its volume no longer does.
    """
    for which, name in ((0, 'index'), (1, 'supplemental_index')):
        cumulative = corrected[CUMULATIVE][which]
        before = FixedTable.read(metadata / CUMULATIVE / f'{CUMULATIVE}_{name}.lbl',
                                 key_columns=cumulative.key_columns)
        positions = cumulative.key_map()
        old_positions = before.key_map()
        checked = 0
        for volume, tables in corrected.items():
            if volume == CUMULATIVE:
                continue
            table = tables[which]
            original = FixedTable.read(metadata / volume / f'{volume}_{name}.lbl',
                                       key_columns=table.key_columns)
            original_positions = original.key_map()
            for i, key in enumerate(table.keys()):
                if before.rows[old_positions[(volume, *key)]] == \
                        original.rows[original_positions[key]]:
                    checked += 1
                    if cumulative.rows[positions[(volume, *key)]] != table.rows[i]:
                        raise ValueError(f'{CUMULATIVE} {name} no longer matches {volume} '
                                         f'for {key}')
        print(f'{CUMULATIVE} {name}: {checked} rows still match their volumes')


#===============================================================================
def _check_counts(changes: dict[str, Counter[str]],
                  totals: dict[str, Counter[str]]) -> None:
    """Check the cumulative's counts against its volumes' and the expected ones.

    Raises:
        ValueError: If a count differs.
    """
    for kind in ('index', 'supplement'):
        if changes[kind] != totals[kind]:
            raise ValueError(f'{CUMULATIVE} {kind} changes {dict(changes[kind])}; its '
                             f'volumes {dict(totals[kind])}')
        if dict(changes[kind]) != EXPECTED[kind]:
            raise ValueError(f'{CUMULATIVE} {kind} changes {dict(changes[kind])}; '
                             f'expected {EXPECTED[kind]}')
    print(f'{CUMULATIVE}: counts match the volumes and the expected numbers')


#===============================================================================
def _wrapped(label: str, column: str, text: str) -> str:
    """A quoted DESCRIPTION value wrapped in the style of the column's own.

    Continuation lines start where the label's own continuation lines start: at the
    first column, as in these labels. No line passes column 78.
    """
    block = re.search(r'NAME\s*=\s*' + column + r'\s.*?^(\s*DESCRIPTION\s*=\s*)"', label,
                      flags=re.S | re.M)
    if block is None:
        raise ValueError(f'{column} has no DESCRIPTION')
    first = 78 - len(block.group(1))
    words = textwrap.wrap('"' + text + '"', width=first)
    rest = textwrap.wrap(' '.join(words[1:]), width=78) if len(words) > 1 else []
    return '\n'.join(words[:1] + rest)


#===============================================================================
def _report(volume: str, changes: dict[str, Counter[str]], moved: bool) -> None:
    """Print the number of rows changed in each column of one volume's tables."""
    parts = [f'{kind} {column} {n}' for kind in ('index', 'supplement')
             for column, n in sorted(changes[kind].items())]
    if moved:
        parts.insert(0, 'supplement reordered')
    print(f'{volume}: ' + (', '.join(parts) or 'no changes'))


if __name__ == '__main__':
    main()
