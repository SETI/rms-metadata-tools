#!/usr/bin/env python
################################################################################
# GO_0xxx_label_values.py - Pin the Galileo SSI index values taken from product labels.
################################################################################
"""Pin the Galileo SSI index values that come from the product labels.

Reads the PDS3 label of every product listed in the index of each volume, GO_0002 to
GO_0023, and writes the values that issue SETI/rms-data-projects#258 says to copy from
the labels into a CSV file for GO_0xxx.py. The correction run therefore reads no product
label. Run this again only if the holdings change.

Values written (columns ``volume, key, column, old, new, reason``):

- **Compression ratios (item 1).** The three ratio columns hold, in the order of their
  bytes in the row, each image's ratio, minimum and maximum, the order of the volumes'
  own IMGINDEX.LBL. The index label names them ENCODING_MIN_COMPRESSION_RATIO,
  ENCODING_MAX_COMPRESSION_RATIO and ENCODING_COMPRESSION_RATIO (item 8), so the label's
  ratio goes under the first name, its minimum under the second and its maximum under
  the third, as in the tour rows. A row is written where the label gives a value that
  differs from the table, and also where the label and the table both give 0, with
  ``old`` equal to ``new``: GO_0xxx.py replaces every other 0 with the new null, and the
  rows whose ``new`` is 0 mark the zeros that are real.
- **DATA_SET_ID (item 9)**, where the label's differs from the table's.
- **The ten missing GO_0018 rows (item 5).** The products of ``REDO/C3/JUPITER`` that
  the metadata index lacks are built from the volume's ``INDEX/IMGINDEX.TAB``, as the
  index's other rows were, and written to ``GO_0xxx_redo_rows.csv``, each with the key
  of the existing row it goes before. The same builder must reproduce every existing
  GO_0018 row byte for byte, apart from ``DATA_SET_ID`` (V1.0 in the index, V1.1 in
  IMGINDEX.TAB and the labels), or the script stops. Their label values are written
  with the others.
- **FRAME_DURATION and SPACECRAFT_CLOCK_START_COUNT (item 10)**, in GO_0016, where the
  label's differs from the table's. Each SL9 product is the playback image of an on-chip
  mosaic; the index took both values from one of its shutter events, the labels give the
  playback image's own.

Usage::

    python scripts/corrections/GO_0xxx_label_values.py METADATA_TREE VOLUMES_TREE OUT_CSV

where the trees are the GO_0xxx directories, e.g. ``$RMS_METADATA/GO_0xxx`` and
``$RMS_VOLUMES/GO_0xxx``. The new rows go to ``GO_0xxx_redo_rows.csv`` beside OUT_CSV.
A summary of the counts goes to standard error.
"""
import argparse
import csv
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from pdsparser import Pds3Label

from metadata_tools.index_support.correct import FixedTable, insert_rows

KEY_COLUMNS = ('FILE_SPECIFICATION_NAME',)

# Index column (named by its current label) -> product label keyword, by byte order.
RATIO_COLUMNS = {
    'ENCODING_MIN_COMPRESSION_RATIO': 'ENCODING_COMPRESSION_RATIO',
    'ENCODING_MAX_COMPRESSION_RATIO': 'ENCODING_MIN_COMPRESSION_RATIO',
    'ENCODING_COMPRESSION_RATIO':     'ENCODING_MAX_COMPRESSION_RATIO',
}
RATIO_FORMAT = '{:.3f}'
FRAME_FORMAT = '{:.3f}'
FRAME_VOLUME = 'GO_0016'

# Item 5: the volume whose metadata index lacks rows of its IMGINDEX.TAB, and the file
# the rows built for it are written to.
REDO_VOLUME = 'GO_0018'
REDO_FILE = 'GO_0xxx_redo_rows.csv'
# Metadata index column -> IMGINDEX.TAB column, where the names differ. The ratios go by
# byte position (item 8).
SOURCE_COLUMNS = {
    'LIGHT_SOURCE_LATITUDE':          'INTERCEPT_POINT_LATITUDE',
    'LIGHT_SOURCE_LONGITUDE':         'INTERCEPT_POINT_LONGITUDE',
    'ENCODING_MIN_COMPRESSION_RATIO': 'ENCODING_COMPRESSION_RATIO',
    'ENCODING_MAX_COMPRESSION_RATIO': 'ENCODING_MIN_COMPRESSION_RATIO',
    'ENCODING_COMPRESSION_RATIO':     'ENCODING_MAX_COMPRESSION_RATIO',
}
# Numeric columns that IMGINDEX.TAB gives as "UNK", and what the metadata index writes.
UNK_VALUES = {'SMEAR_AZIMUTH': '-999.000', 'CENTER_RING_RADIUS': '-9.99000e+02'}
# The one column in which the existing rows may differ from what the builder writes.
UNCHECKED_COLUMN = 'DATA_SET_ID'

REASON_RATIO = '258-1: compression ratio from the product label'
REASON_ZERO = '258-1: the product label also gives 0; keep it'
REASON_DATA_SET = '258-9: DATA_SET_ID from the product label'
REASON_FRAME = '258-10: FRAME_DURATION from the product label'
REASON_CLOCK = '258-10: clock count of the playback image, from the product label'


#===============================================================================
def main() -> None:
    """Write the CSV of label values for every GO_0xxx volume."""
    parser = argparse.ArgumentParser(description=__doc__.partition('\n')[0])
    parser.add_argument('metadata_tree', type=Path, help='the metadata GO_0xxx directory')
    parser.add_argument('volumes_tree', type=Path, help='the volumes GO_0xxx directory')
    parser.add_argument('out_csv', type=Path, help='the CSV file to write')
    args = parser.parse_args()

    redo_csv = args.out_csv.with_name(REDO_FILE)
    if args.out_csv.resolve() == redo_csv.resolve():
        parser.error(f'out_csv may not be {REDO_FILE}, which this script also writes')
    rows: list[dict[str, str]] = []
    counts: Counter[str] = Counter()
    volumes = sorted(p.name for p in args.metadata_tree.glob('GO_00[0-2][0-9]')
                     if p.name != 'GO_0999')
    if len(volumes) == 0:
        parser.error(f'no GO_00nn volume directories in {args.metadata_tree}')
    for volume in volumes:
        table = FixedTable.read(args.metadata_tree / volume / f'{volume}_index.lbl',
                                key_columns=KEY_COLUMNS)
        if volume == REDO_VOLUME:
            new_rows = redo_rows(table, args.volumes_tree / volume)
            _write_redo_rows(redo_csv, new_rows)
            insert_rows(table, [row + table.record_terminator() for _, row in new_rows])
            counts[f'{volume}: rows built from IMGINDEX.TAB'] += len(new_rows)
        for i in range(len(table.rows)):
            key = table.key(i)[0]
            label = Pds3Label(args.volumes_tree / volume / key, method='fast').dict
            rows += _row_values(volume, key, table, i, label, counts)
        print(f'{volume}: {len(table.rows)} rows', file=sys.stderr)

    with args.out_csv.open('w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=['volume', 'key', 'column', 'old', 'new',
                                               'reason'], lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)

    for name, n in sorted(counts.items()):
        print(f'{name}: {n}', file=sys.stderr)


#===============================================================================
def redo_rows(table: FixedTable, volume_dir: Path) -> list[tuple[str, str]]:
    """Build the rows of IMGINDEX.TAB that a metadata index lacks (item 5).

    Parameters:
        table: The volume's metadata index.
        volume_dir: The volume's directory.

    Returns:
        For each missing product, in IMGINDEX.TAB's order, the FILE_SPECIFICATION_NAME of
        the existing row it goes before, and the new row without its record terminator.

    Raises:
        ValueError: If the builder does not reproduce an existing row, or a missing
            product is the last of IMGINDEX.TAB.
    """
    imgindex = FixedTable.read(volume_dir / 'INDEX' / 'IMGINDEX.LBL',
                               key_columns=KEY_COLUMNS)
    positions = table.key_map()
    eol = table.record_terminator()
    missing = []
    for j in range(len(imgindex.rows)):
        key = _metadata_key(imgindex.key(j)[0])
        row = _build_row(table, imgindex, j, key)
        if (key,) not in positions:
            missing.append((j, row))
            continue
        old = table.rows[positions[(key,)]][:-len(eol)]
        (a, b) = table.columns[UNCHECKED_COLUMN].spans()[0]
        if row[:a] + old[a:b] + row[b:] != old:
            raise ValueError(f'{key}: the row built from IMGINDEX.TAB differs from the '
                             f'index:\n{row}\n{old}')

    result = []
    for j, row in missing:
        later = [_metadata_key(imgindex.key(k)[0]) for k in range(j + 1, len(imgindex.rows))]
        before = next((k for k in later if (k,) in positions), None)
        if before is None:
            raise ValueError(f'row {j} of IMGINDEX.TAB is after every indexed row')
        result.append((before, row))
    return result


#===============================================================================
def _metadata_key(name: str) -> str:
    """The metadata index's FILE_SPECIFICATION_NAME for one of IMGINDEX.TAB's.

    ``GO_0018/REDO/C3/JUPITER/C0368976900R.IMG`` becomes
    ``REDO/C3/JUPITER/C0368976900R.LBL``.
    """
    (_, _, path) = name.partition('/')
    return path.removesuffix('.IMG') + '.LBL'


#===============================================================================
def _build_row(table: FixedTable, imgindex: FixedTable, j: int, key: str) -> str:
    """A metadata index row for row `j` of IMGINDEX.TAB, without its record terminator.

    Each field is IMGINDEX.TAB's value of the same (or the mapped) column, written at
    the metadata index's width; the bytes between fields are those of the index's first
    row.
    """
    eol = table.record_terminator()
    table.rows.append(table.rows[0])
    try:
        i = len(table.rows) - 1
        for column in table.columns:
            if column == 'FILE_SPECIFICATION_NAME':
                value = key
            else:
                value = imgindex.field(j, SOURCE_COLUMNS.get(column, column))[0]
                if value.startswith('"'):
                    if value.strip('" ') != 'UNK' or column not in UNK_VALUES:
                        raise ValueError(f'{key}: IMGINDEX.TAB gives {value} for {column}')
                    value = UNK_VALUES[column]
            table.set_field(i, column, [value])
        return table.rows[i][:-len(eol)]
    finally:
        table.rows.pop()


#===============================================================================
def _write_redo_rows(path: Path, rows: list[tuple[str, str]]) -> None:
    """Write the built rows, each with the key of the row it goes before."""
    with path.open('w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f, lineterminator='\n')
        writer.writerow(['before', 'row'])
        writer.writerows(rows)


#===============================================================================
def _row_values(volume: str, key: str, table: FixedTable, i: int,
                label: dict[str, Any], counts: Counter[str]) -> list[dict[str, str]]:
    """The CSV rows for one index row.

    Parameters:
        volume: The volume ID.
        key: The row's FILE_SPECIFICATION_NAME.
        table: The volume's index.
        i: The row index.
        label: The product label, as a dictionary.
        counts: Counts by kind, updated.

    Returns:
        The CSV rows, as dictionaries.
    """
    rows = []

    def add(column: str, old: str, new: str, reason: str) -> None:
        rows.append({'volume': volume, 'key': key, 'column': column, 'old': old,
                     'new': new, 'reason': reason})

    for column, keyword in RATIO_COLUMNS.items():
        old = table.field(i, column)[0]
        value = label.get(keyword)
        if value is None:
            continue
        if not isinstance(value, (int, float)):
            counts[f'ratio {keyword} not a number: {value!r}'] += 1
            continue
        new = RATIO_FORMAT.format(value)
        if float(new) == 0. and float(old) == 0.:
            add(column, old, old, REASON_ZERO)
            counts[f'{column}: label gives 0 (table {old})'] += 1
        elif new != old:
            add(column, old, new, REASON_RATIO)
            counts[f'{column}: from label, table was '
                   f'{"0" if float(old) == 0 else "another value"}'] += 1
        else:
            counts[f'{column}: table already equals label'] += 1

    old = table.field(i, 'DATA_SET_ID')[0]
    new = str(label['DATA_SET_ID'])
    if new != old:
        add('DATA_SET_ID', old, new, REASON_DATA_SET)
        counts[f'DATA_SET_ID {old} -> {new}'] += 1

    if volume == FRAME_VOLUME:
        old = table.field(i, 'FRAME_DURATION')[0]
        new = FRAME_FORMAT.format(label['FRAME_DURATION'])
        if new != old:
            add('FRAME_DURATION', old, new, REASON_FRAME)
            counts[f'FRAME_DURATION {old} -> {new}'] += 1
        old = table.field(i, 'SPACECRAFT_CLOCK_START_COUNT')[0]
        new = str(label['SPACECRAFT_CLOCK_START_COUNT'])
        if new != old:
            add('SPACECRAFT_CLOCK_START_COUNT', old, new, REASON_CLOCK)
            counts['SPACECRAFT_CLOCK_START_COUNT from label'] += 1

    return rows


if __name__ == '__main__':
    main()
