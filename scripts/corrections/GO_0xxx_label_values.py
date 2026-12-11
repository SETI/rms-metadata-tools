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
- **FRAME_DURATION and SPACECRAFT_CLOCK_START_COUNT (item 10)**, in GO_0016, where the
  label's differs from the table's. Each SL9 product is the playback image of an on-chip
  mosaic; the index took both values from one of its shutter events, the labels give the
  playback image's own.

Usage::

    python scripts/corrections/GO_0xxx_label_values.py METADATA_TREE VOLUMES_TREE OUT_CSV

where the trees are the GO_0xxx directories, e.g. ``$RMS_METADATA/GO_0xxx`` and
``$RMS_VOLUMES/GO_0xxx``. A summary of the counts goes to standard error.
"""
import argparse
import csv
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from pdsparser import Pds3Label

from metadata_tools.index_support.correct import FixedTable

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

    rows: list[dict[str, str]] = []
    counts: Counter[str] = Counter()
    volumes = sorted(p.name for p in args.metadata_tree.glob('GO_00[0-2][0-9]')
                     if p.name != 'GO_0999')
    for volume in volumes:
        table = FixedTable.read(args.metadata_tree / volume / f'{volume}_index.lbl',
                                key_columns=KEY_COLUMNS)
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
