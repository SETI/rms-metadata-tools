################################################################################
# scripts/corrections/COUVIS_0xxx.py - Correct the Cassini UVIS index tables.
################################################################################
"""Correct the Cassini UVIS index tables, COUVIS_0001 to COUVIS_0060 and COUVIS_0999.

Applies SETI/rms-data-projects#255, as settled in the answers on the issue, to each
volume's ``COUVIS_nnnn_index.tab`` and ``COUVIS_nnnn_supplemental_index.tab`` and to the
cumulative COUVIS_0999.

Corrections:

- **Item 1.** Each supplement is put in the row order of its index, so that row *i* of
  each table describes the same product: 54 volumes. The index names a product by
  ``FILE_NAME`` (``/COUVIS_0001/DATA/...``), the supplement by ``VOLUME_ID`` and
  ``FILE_SPECIFICATION_NAME`` (``DATA/...``); both forms are kept, as answered on the
  issue.
- **Item 2.** Each index label names the mission, the instrument host and the
  instrument, as the supplement labels do.
- **The six COUVIS_0043 clock counts** (the comment on the issue). Their tick field, 324,
  is above the clock's 255; the product labels give 224.

Every table is checked before it is written: the index may change only in the six clock
counts and the supplement not at all but for its order, no row may be added or removed,
no byte between fields may change, the index's rows may not move, both tables must then
name the same product in every row, and each cumulative table must still match its
volumes wherever it did before. Only the tables that change are written.

Usage::

    python scripts/corrections/COUVIS_0xxx.py METADATA OUTPUT [--volumes V ...] [--check]

where METADATA is the COUVIS_0xxx directory of the metadata tree. The corrected tables
are written to OUTPUT/COUVIS_nnnn/. With ``--check``, nothing is written and only the
counts are reported.
"""
import argparse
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

CUMULATIVE = 'COUVIS_0999'
INDEX_KEY = ('FILE_NAME',)
SUPPLEMENT_KEY = ('VOLUME_ID', 'FILE_SPECIFICATION_NAME')

# Item 2
INSTRUMENT_EDITS = [
    LabelEdit('MISSION_NAME', 'insert', value='"CASSINI-HUYGENS"'),
    LabelEdit('INSTRUMENT_HOST_NAME', 'insert', value='"CASSINI ORBITER"'),
    LabelEdit('INSTRUMENT_HOST_ID', 'insert', value='CO'),
    LabelEdit('INSTRUMENT_NAME', 'insert', value='"ULTRAVIOLET IMAGING SPECTROGRAPH"'),
    LabelEdit('INSTRUMENT_ID', 'insert', value='"UVIS"'),
]

# The six clock counts, by FILE_NAME.
CLOCKS = [
    ('/COUVIS_0043/DATA/D2013_108/HDAC2013_108_09_03.LBL', '1744970301'),
    ('/COUVIS_0043/DATA/D2013_148/FUV2013_148_02_18.LBL', '1748402051'),
    ('/COUVIS_0043/DATA/D2013_148/EUV2013_148_02_18.LBL', '1748402051'),
    ('/COUVIS_0043/DATA/D2013_163/HDAC2013_163_15_15.LBL', '1749744651'),
    ('/COUVIS_0043/DATA/D2013_166/FUV2013_166_05_00.LBL', '1749966961'),
    ('/COUVIS_0043/DATA/D2013_166/EUV2013_166_05_00.LBL', '1749966961'),
]
REASON_CLOCK = '255: the tick field the product label gives'

# The numbers of rows that change, over COUVIS_0999; each must equal the sum over the
# volumes.
EXPECTED = {'index': {'SPACECRAFT_CLOCK_START_COUNT': 6}, 'supplement': {}}

# The tables whose supplement is already in step with the index, as the issue lists them.
IN_STEP = {'COUVIS_0006', 'COUVIS_0009', 'COUVIS_0010', 'COUVIS_0012', 'COUVIS_0013',
           'COUVIS_0030', CUMULATIVE}


#===============================================================================
def main() -> None:
    """Correct the selected volumes and the cumulative, check them, and write them."""
    parser = argparse.ArgumentParser(description=__doc__.partition('\n')[0])
    parser.add_argument('metadata', type=Path, help='the metadata COUVIS_0xxx directory')
    parser.add_argument('output', type=Path, help='where to write the corrections')
    parser.add_argument('--volumes', nargs='+', help='volumes to correct (default: all)')
    parser.add_argument('--check', action='store_true', help='report only; write nothing')
    args = parser.parse_args()
    if args.output.resolve().is_relative_to(args.metadata.resolve()):
        parser.error('the output directory must not be in the metadata directory')

    found = sorted(p.name for p in args.metadata.glob('COUVIS_[0-9][0-9][0-9][0-9]'))
    if len(found) == 0:
        parser.error(f'no COUVIS_nnnn volume directories in {args.metadata}')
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
        original = FixedTable.read(args.metadata / volume / f'{volume}_index.lbl',
                                   key_columns=INDEX_KEY)
        _report(volume, changes, moved, relabeled=index.label != original.label)
        if volume == CUMULATIVE:
            check_cumulative(args.metadata, corrected)
            if args.volumes is None:
                _check_counts(changes, totals)
        else:
            for kind in totals:
                totals[kind].update(changes[kind])

    if reordered != set(volumes) - IN_STEP:
        raise ValueError(f'reordered {sorted(reordered)}; the issue lists every volume '
                         f'but {sorted(IN_STEP)}')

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
        metadata: The metadata COUVIS_0xxx directory.
        volume: The volume ID, or COUVIS_0999.

    Returns:
        The corrected index and supplement, the number of rows changed in each column of
        each, and whether the supplement's rows were reordered.

    Raises:
        ValueError: If a correction cannot be made as named, or the result fails a check.
    """
    index_path = metadata / volume / f'{volume}_index.lbl'
    supplement_path = metadata / volume / f'{volume}_supplemental_index.lbl'
    index_before = FixedTable.read(index_path, key_columns=INDEX_KEY)
    supplement_before = FixedTable.read(supplement_path, key_columns=SUPPLEMENT_KEY)
    index = FixedTable.read(index_path, key_columns=INDEX_KEY)
    supplement = FixedTable.read(supplement_path, key_columns=SUPPLEMENT_KEY)

    # Item 1
    order = [_supplement_key(index, i) for i in range(len(index.rows))]
    moved = reorder_rows(supplement, order) > 0

    # Item 2
    index.edit_label(INSTRUMENT_EDITS)

    # The clock counts
    keys = set(index.keys())
    apply_value_corrections(index, [
        ValueCorrection(key=(name,), column='SPACECRAFT_CLOCK_START_COUNT',
                        old=f'1/{seconds}.324', new=f'1/{seconds}.224',
                        reason=REASON_CLOCK, volume='COUVIS_0043')
        for (name, seconds) in CLOCKS if (name,) in keys])

    changes = {'index': _check(volume, 'index', index_before, index,
                               {'SPACECRAFT_CLOCK_START_COUNT'}, may_move=False),
               'supplement': _check(volume, 'supplement', supplement_before, supplement,
                                    set(), may_move=True)}
    for i in range(len(index.rows)):
        if _supplement_key(index, i) != supplement.key(i):
            raise ValueError(f'{volume}: row {i + 1} of the index and the supplement name '
                             f'different products')
    return index, supplement, changes, moved


#===============================================================================
def _supplement_key(index: FixedTable, i: int) -> tuple[str, ...]:
    """The supplement's key for row `i` of the index.

    ``/COUVIS_0001/DATA/D1999_007/HSP1999_007_16_53.LBL`` becomes ``COUVIS_0001`` and
    ``DATA/D1999_007/HSP1999_007_16_53.LBL``.
    """
    name = index.field(i, 'FILE_NAME')[0]
    (empty, volume, spec) = name.split('/', 2)
    if empty != '' or not volume.startswith('COUVIS_'):
        raise ValueError(f'row {i + 1} of the index names {name}')
    return (volume, spec)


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
        # The keys of both tables are the same in a volume and in the cumulative.
        for volume, tables in corrected.items():
            if volume == CUMULATIVE:
                continue
            table = tables[which]
            original = FixedTable.read(metadata / volume / f'{volume}_{name}.lbl',
                                       key_columns=table.key_columns)
            original_positions = original.key_map()
            for i, key in enumerate(table.keys()):
                if before.rows[old_positions[key]] == \
                        original.rows[original_positions[key]]:
                    checked += 1
                    if cumulative.rows[positions[key]] != table.rows[i]:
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
def _report(volume: str, changes: dict[str, Counter[str]], moved: bool, *,
            relabeled: bool) -> None:
    """Print what changed in one volume's tables: the index label, the supplement's
    row order, and the number of rows changed in each column."""
    parts = [f'{kind} {column} {n}' for kind in ('index', 'supplement')
             for column, n in sorted(changes[kind].items())]
    if moved:
        parts.insert(0, 'supplement reordered')
    if relabeled:
        parts.insert(0, 'index label')
    print(f'{volume}: ' + (', '.join(parts) or 'no changes'))


if __name__ == '__main__':
    main()
