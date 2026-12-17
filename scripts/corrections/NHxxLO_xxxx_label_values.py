#!/usr/bin/env python
################################################################################
# scripts/corrections/NHxxLO_xxxx_label_values.py - Pin the LORRI label values.
################################################################################
"""Pin the New Horizons LORRI supplement values that only the product labels give.

Writes ``NHxxLO_xxxx_label_values.csv`` for NHxxLO_xxxx.py, so that the correction run
reads no product label (SETI/rms-data-projects#262, as answered on the issue). For each
row of the 14 volumes' supplements, where the label differs from the supplement:

- ``SEQUENCE_ID``: the label's ``NEWHORIZONS:SEQUENCE_ID`` (item 6).
- ``EXPOSURE_DURATION``: the label's, to four decimal places (item 6); the column is
  ``F7.3`` now and becomes ``F7.4``.
- Each column of a vector or distance the label gives as ``"N/A"`` (item 4), with the new
  value ``N/A``; NHxxLO_xxxx.py writes the column's fill value there.

The reason column is left empty: NHxxLO_xxxx.py gives each column's reason, rather than
the file repeating it on every row.

The cumulatives take their volumes' values. Only the head of each label is read, up to
``NEWHORIZONS:APPROX_TARGET_LINE``, which follows every keyword used here; the heads are
kept in CACHE, so a second run reads no label from the network.

Usage::

    python scripts/corrections/NHxxLO_xxxx_label_values.py METADATA CACHE OUT_DIR
        [--volumes URL] [--workers N]

where METADATA is the NHxxLO_xxxx directory of the metadata tree, and URL is the root of
the volumes tree (default ``https://pds-rings.seti.org/holdings/volumes``).
"""
import argparse
import csv
import functools
import re
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path

from metadata_tools.index_support.correct import FixedTable

KEY = ('VOLUME_ID', 'FILE_SPECIFICATION_NAME')
OUT_CSV = 'NHxxLO_xxxx_label_values.csv'
FIELDS = ['volume', 'key', 'column', 'old', 'new', 'reason']
HEAD_BYTES = 24576
ATTEMPTS = 10
# The keyword itself; the newer labels name it earlier, in a comment.
LAST_KEYWORD = re.compile(r'^NEWHORIZONS:APPROX_TARGET_LINE\s*=', re.MULTILINE)

# Supplement columns -> the label keyword that gives them.
VECTORS = {
    'SC_TARGET_POSITION_VECTOR': [f'SC_TARGET_POSITION_VECTOR_{c}' for c in 'XYZ'],
    'SC_TARGET_VELOCITY_VECTOR': [f'SC_TARGET_VELOCITY_VECTOR_{c}' for c in 'XYZ'],
    'TARGET_CENTER_DISTANCE': ['TARGET_CENTER_DISTANCE'],
    'TARGET_SUN_POSITION_VECTOR': [f'TARGET_SUN_POSITION_VECTOR_{c}' for c in 'XYZ'],
    'TARGET_SUN_VELOCITY_VECTOR': [f'TARGET_SUN_VELOCITY_VECTOR_{c}' for c in 'XYZ'],
    'SOLAR_DISTANCE': ['SOLAR_DISTANCE'],
    'SC_SUN_POSITION_VECTOR': [f'SC_SUN_POSITION_VECTOR_{c}' for c in 'XYZ'],
    'SC_SUN_VELOCITY_VECTOR': [f'SC_SUN_VELOCITY_VECTOR_{c}' for c in 'XYZ'],
    'SPACECRAFT_SOLAR_DISTANCE': ['SPACECRAFT_SOLAR_DISTANCE'],
    'SC_EARTH_POSITION_VECTOR': [f'SC_EARTH_POSITION_VECTOR_{c}' for c in 'XYZ'],
    'SC_GEOCENTRIC_DISTANCE': ['SC_GEOCENTRIC_DISTANCE'],
    'QUATERNION': [f'QUATERNIAN_{n}' for n in range(1, 5)],
}



#===============================================================================
def main() -> None:
    """Write the CSV of label values."""
    parser = argparse.ArgumentParser(description=__doc__.partition('\n')[0])
    parser.add_argument('metadata', type=Path, help='the metadata NHxxLO_xxxx directory')
    parser.add_argument('cache', type=Path, help='where the label heads are kept')
    parser.add_argument('out_dir', type=Path, help='where to write the CSV file')
    parser.add_argument('--volumes', default='https://pds-rings.seti.org/holdings/volumes',
                        help='the root of the volumes tree')
    parser.add_argument('--workers', type=int, default=4,
                        help='labels read at once (default 4)')
    args = parser.parse_args()

    labels = sorted(args.metadata.glob('NH[A-Z0-9][A-Z0-9]LO_[12]001/'
                                       '*_supplemental_index.lbl'))
    if len(labels) != 14:
        parser.error(f'expected the 14 volumes in {args.metadata}, found {len(labels)}')
    rows: list[dict[str, str]] = []
    unpinned: list[str] = []
    for label in labels:
        volume = label.parent.name
        table = FixedTable.read(label, key_columns=KEY)
        specs = [table.key(i)[1] for i in range(len(table.rows))]
        with ThreadPoolExecutor(args.workers) as pool:
            heads = list(pool.map(functools.partial(_head, args, volume), specs))
        for i, (spec, head) in enumerate(zip(specs, heads, strict=True)):
            rows += _row_values(volume, spec, table, i, head, unpinned)
        print(f'{volume}: {len(specs)} rows', file=sys.stderr)

    with (args.out_dir / OUT_CSV).open('w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS, lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
    print(f'{OUT_CSV}: {len(rows)} values', file=sys.stderr)
    for column in sorted({r['column'] for r in rows}):
        print(f'  {column}: {sum(r["column"] == column for r in rows)}', file=sys.stderr)
    if len(unpinned) > 0:
        print(f'{len(unpinned)} exposures have more than four decimal places; rounded:',
              file=sys.stderr)
        for line in unpinned[:20]:
            print(f'  {line}', file=sys.stderr)


#===============================================================================
def _head(args: argparse.Namespace, volume: str, spec: str) -> str:
    """The head of a product label, from the cache or the volumes tree."""
    cached = args.cache / volume / spec
    try:
        return str(cached.read_text(encoding='latin-1'))
    except FileNotFoundError:
        pass
    url = f'{args.volumes}/NHxxLO_xxxx/{volume}/{spec}'
    text = _fetch(url, HEAD_BYTES)
    if LAST_KEYWORD.search(text) is None:
        text = _fetch(url, None)
    match = LAST_KEYWORD.search(text)
    if match is None:
        raise ValueError(f'{url}: no NEWHORIZONS:APPROX_TARGET_LINE')
    end = text.find('\n', match.start())
    text = text[:end + 1]
    cached.parent.mkdir(parents=True, exist_ok=True)
    cached.write_text(text, encoding='latin-1')
    return text


#===============================================================================
def _fetch(url: str, size: int | None) -> str:
    """The first `size` bytes of a URL, or all of it."""
    headers = {'User-Agent': 'rms-metadata-tools'}
    if size is not None:
        headers['Range'] = f'bytes=0-{size - 1}'
    for attempt in range(ATTEMPTS):
        try:
            request = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(request, timeout=60) as response:
                return str(response.read().decode('latin-1'))
        except OSError:
            if attempt == ATTEMPTS - 1:
                raise
            # The server answers 503 when it is busy; wait longer each time.
            time.sleep(min(2 ** attempt, 60))
    raise AssertionError('unreachable')


#===============================================================================
def _keyword(head: str, name: str) -> str:
    """The text of a label keyword's value, with its lines joined."""
    match = re.search(rf'^{re.escape(name)}\s*=(.*?)(?=^[A-Z])', head,
                      re.MULTILINE | re.DOTALL)
    if match is None:
        raise ValueError(f'the label has no {name}')
    return ' '.join(match.group(1).split())


#===============================================================================
def _row_values(volume: str, spec: str, table: FixedTable, i: int, head: str,
                unpinned: list[str]) -> list[dict[str, str]]:
    """The values of one row that differ from its label."""
    rows = []
    sequence = _keyword(head, 'NEWHORIZONS:SEQUENCE_ID')
    if not (sequence.startswith('"') and sequence.endswith('"')):
        raise ValueError(f'{volume} {spec}: SEQUENCE_ID {sequence}')
    sequence = sequence[1:-1].strip()
    old = table.field(i, 'SEQUENCE_ID')[0]
    if sequence != old:
        rows.append(_row(volume, spec, 'SEQUENCE_ID', old, sequence))

    exposure = _keyword(head, 'EXPOSURE_DURATION').removesuffix('<s>').strip()
    value = Decimal(exposure)
    new = f'{value:.4f}'
    if Decimal(new) != value:
        unpinned.append(f'{volume} {spec}: {exposure}')
    old = table.field(i, 'EXPOSURE_DURATION')[0]
    if new != old:
        rows.append(_row(volume, spec, 'EXPOSURE_DURATION', old, new))

    for keyword, columns in VECTORS.items():
        if '"N/A"' in _keyword(head, keyword):
            for column in columns:
                old = table.field(i, column)[0]
                if float(old) != 0.:
                    raise ValueError(f'{volume} {spec}: the label gives {keyword} as N/A, '
                                     f'but {column} is {old}')
                rows.append(_row(volume, spec, column, old, 'N/A'))
    return rows


#===============================================================================
def _row(volume: str, key: str, column: str, old: str, new: str) -> dict[str, str]:
    """One CSV row, its reason left to NHxxLO_xxxx.py."""
    return {'volume': volume, 'key': key, 'column': column, 'old': old, 'new': new,
            'reason': ''}


if __name__ == '__main__':
    main()
