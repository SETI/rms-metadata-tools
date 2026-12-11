#!/usr/bin/env python
################################################################################
# GO_0xxx.py - Correct the Galileo SSI index tables (SETI/rms-data-projects#258).
################################################################################
"""Correct the Galileo SSI index tables, GO_0002 to GO_0023 and the cumulative GO_0999.

Applies the items of SETI/rms-data-projects#258 that need no further decision to each
volume's ``GO_nnnn_index.tab`` and its label, and the same corrections to the cumulative
``GO_0999_index.tab``. The supplemental indexes are not changed here.

Corrections:

- **Item 1, compression ratios.** The 646 to 662 rows per column whose product label
  gives a ratio get it (from ``GO_0xxx_label_values.csv``, which
  ``GO_0xxx_label_values.py`` writes). Every other 0 becomes -999, which becomes the
  three columns' ``NULL_CONSTANT``, since 0 is a real ratio; the zeros the labels give
  are kept. The values go by byte position, the order of IMGINDEX.LBL, so they are right
  whether or not the columns are renamed for item 8.
- **Item 2, index part.** ``EXPOSURE_DURATION`` no longer declares 0 as its
  ``NULL_CONSTANT``: 301 rows give a real exposure of 0.
- **Item 5.** GO_0018 and GO_0999 get the ten rows of ``REDO/C3/JUPITER`` that they
  lacked, built from the volume's IMGINDEX.TAB and pinned in ``GO_0xxx_redo_rows.csv``
  (see ``GO_0xxx_label_values.py``), each in IMGINDEX.TAB's place. They are added before
  any other correction, which then applies to them as to every row.
- **Item 9.** ``DATA_SET_ID`` from the product labels: V1.0 to V1.1 in the 3,993 tour
  rows.
- **Item 10.** The 26 SL9 rows of GO_0016 get the labels' ``SPACECRAFT_CLOCK_START_COUNT``,
  the count of the playback image, and the 8 with ``FRAME_DURATION`` 2.333 get the labels'
  8.667. The index took both from one shutter event of each on-chip mosaic.
  ``IMAGE_ID`` and ``IMAGE_TIME`` stay as the labels give them.
- **Item 11.** ``SMEAR_MAGNITUDE`` 0.1 (all 3,993 tour rows) becomes the null, -999.
- **Item 12.** ``SOLAR_DISTANCE`` 777909100, the documented fill, becomes -999 (5,354
  rows).
- **Item 14.** Pixel scales of 0, the documented fill, become -999 (248 rows each), and
  the closest-approach times ``-73T69:12:71Z`` become ``UNK`` (48 rows each).
- **Item 15.** The three values cut short in E12.6 columns become -999.
- **Item 8.** Columns 49, 50 and 51 are renamed ENCODING_COMPRESSION_RATIO,
  ENCODING_MIN_COMPRESSION_RATIO and ENCODING_MAX_COMPRESSION_RATIO, the order of the
  volumes' IMGINDEX.LBL, each with the DESCRIPTION that goes with its name. The values
  stay where they are. These renames are made last, so the corrections above name the
  columns as the original label does.
- **Item 13.** ``NTV_SAT_TIME_FROM_CLOSEST_APR`` is renamed
  ``NTV_SAT_TIME_FROM_CLOSEST_APRH``, as the product labels name it.

Not done here: item 4 (a supplement DESCRIPTION), 6 (supplement regeneration), 7 (left
as is), and the supplement parts of items 1 and 2.

Each null is written as the column already writes it, e.g. ``-9.99000e+02`` in an E12.6
column. Every table is checked before it is written: the changes must lie only in the
named columns, no row may be removed or move but for the rows added, only item 5's rows
may be added, no byte between fields may change, and the cumulative must still match its
volumes wherever it did before, and in every added row.

Usage::

    python scripts/corrections/GO_0xxx.py METADATA_TREE OUTPUT_TREE [--volumes V ...]
                                          [--check]

where METADATA_TREE is the GO_0xxx directory of the metadata holdings. The corrected
tables are written to OUTPUT_TREE/GO_nnnn/. With ``--check``, nothing is written and only
the counts are reported.
"""
import argparse
import csv
import sys
from collections import Counter
from dataclasses import replace
from pathlib import Path

from metadata_tools.index_support.correct import (
    FixedTable,
    LabelEdit,
    Rule,
    ValueCorrection,
    apply_rules,
    apply_value_corrections,
    compare_tables,
    insert_rows,
    read_corrections,
    reorder_rows,
    substitute,
)

LABEL_VALUES = Path(__file__).with_name('GO_0xxx_label_values.csv')
REDO_ROWS = Path(__file__).with_name('GO_0xxx_redo_rows.csv')
REDO_VOLUME = 'GO_0018'
CUMULATIVE = 'GO_0999'
VOLUME_KEY = ('FILE_SPECIFICATION_NAME',)
CUMULATIVE_KEY = ('VOLUME_ID', 'FILE_SPECIFICATION_NAME')

RATIO_COLUMNS = ('ENCODING_MIN_COMPRESSION_RATIO',
                 'ENCODING_MAX_COMPRESSION_RATIO',
                 'ENCODING_COMPRESSION_RATIO')
F83_NULL = '-999.000'
E126_NULL = '-9.99000e+02'
FILL_TIME = '-73T69:12:71Z'

LABEL_EDITS = [
    *[LabelEdit('NULL_CONSTANT', 'set', value='-999.', column=c) for c in RATIO_COLUMNS],
    LabelEdit('NULL_CONSTANT', 'remove', column='EXPOSURE_DURATION'),
]

# Items 8 and 13: the column renames, made after every value correction. Each target name
# of item 8 is in use until its column is renamed, so column 51 goes through a temporary
# name. Each ratio column's DESCRIPTION moves with its name.
RATIO_TEMP = 'ENCODING_RATIO_BEING_RENAMED'
DESCRIPTIONS = {
    'ENCODING_COMPRESSION_RATIO':     '"ICT or lossless mean compression ratio."',
    'ENCODING_MIN_COMPRESSION_RATIO': '"ICT or lossless minimum compression ratio."',
    'ENCODING_MAX_COMPRESSION_RATIO': '"ICT or lossless maximum compression ratio."',
}
RENAMES = [
    ('ENCODING_COMPRESSION_RATIO',     RATIO_TEMP),
    ('ENCODING_MIN_COMPRESSION_RATIO', 'ENCODING_COMPRESSION_RATIO'),
    ('ENCODING_MAX_COMPRESSION_RATIO', 'ENCODING_MIN_COMPRESSION_RATIO'),
    (RATIO_TEMP,                       'ENCODING_MAX_COMPRESSION_RATIO'),
    ('NTV_SAT_TIME_FROM_CLOSEST_APR',  'NTV_SAT_TIME_FROM_CLOSEST_APRH'),
]
RENAME_EDITS = [
    *[LabelEdit('NAME', 'set', value=new, column=old) for (old, new) in RENAMES],
    *[LabelEdit('DESCRIPTION', 'set', value=text, column=name)
      for name, text in DESCRIPTIONS.items()],
]
# The names of columns 49 to 51 after the renames, as in IMGINDEX.LBL.
RATIO_ORDER = ['ENCODING_COMPRESSION_RATIO',
               'ENCODING_MIN_COMPRESSION_RATIO',
               'ENCODING_MAX_COMPRESSION_RATIO']

# Item 15: values cut short in E12.6 columns, by (volume, file).
CUT_SHORT = [
    ('GO_0017', 'C3/RINGS/C0368976000R.LBL', 'HORIZONTAL_PIXEL_SCALE', '-9.990000e+0'),
    ('GO_0017', 'C3/RINGS/C0368976000R.LBL', 'VERTICAL_PIXEL_SCALE', '-9.990000e+0'),
    ('GO_0017', 'C3/RINGS/C0368992339R.LBL', 'HORIZONTAL_PIXEL_SCALE', '-9.990000e+0'),
    ('GO_0017', 'C3/RINGS/C0368992339R.LBL', 'VERTICAL_PIXEL_SCALE', '-9.990000e+0'),
    ('GO_0018', 'E4/EUROPA/C0374667300R.LBL', 'SLANT_DISTANCE', '-5.478250e+0'),
]
REASON_CUT = '258-15: negative value cut short in E12.6; never real'

# The number of rows each column changes in, over GO_0999, by the columns' new names: the
# issue's counts, and for each ratio column the values its labels give (646, 646 and 644)
# plus the 11,080 zeros that become the null.
EXPECTED_CUMULATIVE = {
    'DATA_SET_ID': 3993,
    'FRAME_DURATION': 8,
    'SPACECRAFT_CLOCK_START_COUNT': 26,
    'SMEAR_MAGNITUDE': 3993,
    'SOLAR_DISTANCE': 5354,
    'HORIZONTAL_PIXEL_SCALE': 248 + 2,
    'VERTICAL_PIXEL_SCALE': 248 + 2,
    'SLANT_DISTANCE': 1,
    'NTV_TIME_FROM_CLOSEST_APPROACH': 48,
    'NTV_SAT_TIME_FROM_CLOSEST_APRH': 48,
    'ENCODING_COMPRESSION_RATIO': 646 + 11080,
    'ENCODING_MIN_COMPRESSION_RATIO': 646 + 11080,
    'ENCODING_MAX_COMPRESSION_RATIO': 644 + 11080,
}


#===============================================================================
def main() -> None:
    """Correct the selected volumes and the cumulative, check them, and write them."""
    parser = argparse.ArgumentParser(description=__doc__.partition('\n')[0])
    parser.add_argument('metadata_tree', type=Path, help='the metadata GO_0xxx directory')
    parser.add_argument('output_tree', type=Path, help='where to write the corrections')
    parser.add_argument('--volumes', nargs='+', help='volumes to correct (default: all)')
    parser.add_argument('--check', action='store_true', help='report only; write nothing')
    args = parser.parse_args()
    if args.output_tree.resolve().is_relative_to(args.metadata_tree.resolve()):
        parser.error('the output tree must not be in the metadata tree')

    all_volumes = sorted(p.name for p in args.metadata_tree.glob('GO_0[0-9][0-9][0-9]'))
    volumes = args.volumes or all_volumes
    unknown = sorted(set(volumes) - set(all_volumes))
    if len(unknown) > 0:
        parser.error(f'not in the metadata tree: {unknown}')

    corrected: dict[str, FixedTable] = {}
    totals: Counter[str] = Counter()
    for volume in [v for v in volumes if v != CUMULATIVE]:
        corrected[volume], changes = correct(args.metadata_tree, volume, VOLUME_KEY)
        totals.update(changes)
        _report(volume, changes)

    if CUMULATIVE in volumes:
        cumulative, changes = correct(args.metadata_tree, CUMULATIVE, CUMULATIVE_KEY)
        corrected[CUMULATIVE] = cumulative
        _report(CUMULATIVE, changes)
        check_cumulative(args.metadata_tree, cumulative, corrected)
        if args.volumes is None:
            _check_counts(changes, totals)

    if args.check:
        print('--check: nothing written')
        return
    for volume, table in corrected.items():
        directory = args.output_tree / volume
        directory.mkdir(parents=True, exist_ok=True)
        table.write(directory / f'{volume}_index.lbl')
        print(f'wrote {directory}')


#===============================================================================
def correct(tree: Path, volume: str,
            key_columns: tuple[str, ...]) -> tuple[FixedTable, Counter[str]]:
    """Correct one index table and check the result.

    Parameters:
        tree: The metadata GO_0xxx directory.
        volume: The volume ID, or GO_0999 for the cumulative.
        key_columns: The columns that identify a row.

    Returns:
        The corrected table, and the number of rows changed in each column.

    Raises:
        ValueError: If a correction cannot be made as named, or the result fails a check.
    """
    path = tree / volume / f'{volume}_index.lbl'
    before = FixedTable.read(path, key_columns=key_columns)
    table = FixedTable.read(path, key_columns=key_columns)
    cumulative = volume == CUMULATIVE
    added = _insert_redo_rows(table, volume)
    keys = set(table.keys())

    table.edit_label(LABEL_EDITS)

    # Item 1, 9 and 10: values from the product labels, then item 15.
    label_values = [c for c in read_corrections(LABEL_VALUES, cumulative=cumulative)
                    if c.key in keys]
    cut_short = [ValueCorrection(key=(v, f) if cumulative else (f,), column=column,
                                 old=old, new=E126_NULL, reason=REASON_CUT, volume=v)
                 for (v, f, column, old) in CUT_SHORT
                 if ((v, f) if cumulative else (f,)) in keys]
    apply_value_corrections(table, label_values + cut_short)

    # Item 1: every other ratio of 0 becomes the null; the zeros a label gives stay.
    rules: list[Rule] = []
    for column in RATIO_COLUMNS:
        real_zeros = {c.key for c in label_values
                      if c.column == column and float(c.new) == 0.}
        rules.append(replace(substitute(f'258-1 {column}', column, {'0.000': F83_NULL}),
                             keys=frozenset(keys - real_zeros)))

    rules += [
        substitute('258-11', 'SMEAR_MAGNITUDE', {'0.100': F83_NULL}),
        substitute('258-12', 'SOLAR_DISTANCE', {'7.779091e+08': E126_NULL}),
        substitute('258-14 H', 'HORIZONTAL_PIXEL_SCALE', {'0.000000e+00': E126_NULL}),
        substitute('258-14 V', 'VERTICAL_PIXEL_SCALE', {'0.000000e+00': E126_NULL}),
        substitute('258-14 T', 'NTV_TIME_FROM_CLOSEST_APPROACH', {FILL_TIME: 'UNK'}),
        substitute('258-14 S', 'NTV_SAT_TIME_FROM_CLOSEST_APR', {FILL_TIME: 'UNK'}),
    ]
    apply_rules(table, rules)

    # Items 8 and 13.
    table.edit_label(RENAME_EDITS)

    changes = compare_tables(before, table)
    problems = []
    # By byte position, not label order: the values were mapped by position.
    names = sorted(table.columns, key=lambda name: table.columns[name].start)
    start = names.index(RATIO_ORDER[0])
    if names[start:start + 3] != RATIO_ORDER:
        problems.append(f'the ratio columns are in the order {names[start:start + 3]}')
    if changes.outside != 0:
        problems.append(f'{changes.outside} rows changed between fields')
    if set(changes.added) != added or len(changes.removed) > 0:
        problems.append(f'rows were removed, or other rows added: {changes.added}')
    order = table.keys()
    if [k for k in order if k not in added] != before.keys():
        problems.append('rows moved')
    extra = sorted(set(changes.fields) - set(EXPECTED_CUMULATIVE))
    if len(extra) > 0:
        problems.append(f'unexpected columns changed: {extra}')
    if len(problems) > 0:
        raise ValueError(f'{volume}: ' + '; '.join(problems))
    return table, changes.fields


#===============================================================================
def _insert_redo_rows(table: FixedTable, volume: str) -> set[tuple[str, ...]]:
    """Item 5: add the pinned GO_0018 rows to GO_0018 or GO_0999, each in its place.

    Parameters:
        table: The table, changed in place.
        volume: Its volume ID.

    Returns:
        The keys of the rows added; none for any other volume.

    Raises:
        ValueError: If a row cannot be added, or the row it goes before is missing.
    """
    if volume not in (REDO_VOLUME, CUMULATIVE):
        return set()
    with REDO_ROWS.open(newline='', encoding='utf-8') as f:
        entries = list(csv.DictReader(f))
    old = table.keys()
    count = len(table.rows)
    insert_rows(table, [e['row'] + table.record_terminator() for e in entries])
    new = [table.key(i) for i in range(count, len(table.rows))]

    goes_before: dict[tuple[str, ...], list[tuple[str, ...]]] = {}
    for entry, key in zip(entries, new, strict=True):
        before = (REDO_VOLUME, entry['before']) if volume == CUMULATIVE \
            else (entry['before'],)
        goes_before.setdefault(before, []).append(key)
    missing = sorted(set(goes_before) - set(old))
    if len(missing) > 0:
        raise ValueError(f'{volume}: no rows {missing} for the new rows to go before')
    order = []
    for key in old:
        order += goes_before.get(key, [])
        order.append(key)
    reorder_rows(table, order)
    return set(new)


#===============================================================================
def check_cumulative(tree: Path, cumulative: FixedTable,
                     corrected: dict[str, FixedTable]) -> None:
    """Check that the cumulative still matches each corrected volume.

    Every cumulative row that was identical to its volume's row before must be identical
    after, and so must every row added to both.

    Parameters:
        tree: The metadata GO_0xxx directory.
        cumulative: The corrected cumulative table.
        corrected: The corrected volume tables, by volume ID.

    Raises:
        ValueError: If a row that matched its volume no longer does.
    """
    before = FixedTable.read(tree / CUMULATIVE / f'{CUMULATIVE}_index.lbl',
                             key_columns=CUMULATIVE_KEY)
    positions = cumulative.key_map()
    old_positions = before.key_map()
    checked = 0
    for volume, table in corrected.items():
        if volume == CUMULATIVE:
            continue
        original = FixedTable.read(tree / volume / f'{volume}_index.lbl',
                                   key_columns=VOLUME_KEY)
        original_positions = original.key_map()
        for i, (name,) in enumerate(table.keys()):
            j = positions[(volume, name)]
            new = (name,) not in original_positions
            if new or before.rows[old_positions[(volume, name)]] == \
                    original.rows[original_positions[(name,)]]:
                checked += 1
                if cumulative.rows[j] != table.rows[i]:
                    raise ValueError(f'{CUMULATIVE} no longer matches {volume} for {name}')
    print(f'{CUMULATIVE}: {checked} rows still match their volumes')


#===============================================================================
def _check_counts(cumulative: Counter[str], totals: Counter[str]) -> None:
    """Check the cumulative's counts against the volumes' and the expected ones.

    Raises:
        ValueError: If a count differs.
    """
    if cumulative != totals:
        raise ValueError(f'{CUMULATIVE} changes {dict(cumulative)}; the volumes '
                         f'{dict(totals)}')
    if dict(cumulative) != EXPECTED_CUMULATIVE:
        raise ValueError(f'{CUMULATIVE} changes {dict(cumulative)}; expected '
                         f'{EXPECTED_CUMULATIVE}')
    print('counts match the volumes and the expected numbers')


#===============================================================================
def _report(volume: str, changes: Counter[str]) -> None:
    """Print the number of rows changed in each column of one table."""
    text = ', '.join(f'{c} {n}' for c, n in sorted(changes.items())) or 'no changes'
    print(f'{volume}: {text}', file=sys.stdout)


if __name__ == '__main__':
    main()
