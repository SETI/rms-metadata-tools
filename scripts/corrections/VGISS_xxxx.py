################################################################################
# scripts/corrections/VGISS_xxxx.py - Correct the Voyager ISS index tables.
################################################################################
"""Correct the Voyager ISS raw image and supplemental index tables.

Applies SETI/rms-data-projects#260, as settled in the answers on the issue, to each
volume's ``VGISS_nnnn_raw_image_index.tab`` and ``VGISS_nnnn_supplemental_index.tab`` in
VGISS_5xxx to VGISS_8xxx, and to the cumulative tables VGISS_5999 to VGISS_8999.

Corrections:

- **Item 1.** Every raw image index label declares ``EXPOSURE_DURATION`` ``BYTES = 9``,
  its FORMAT's width and the table's, not 7.
- **Item 2.** The 16 dark frames with no time get the time of their clock stop count:
  ``IMAGE_TIME`` in the raw image index, and ``STOP_TIME`` and, one exposure earlier,
  ``START_TIME`` in the supplement. ``C3940530`` gets its exposure, 5 ms, from its VICAR
  header. ``C4070710`` is left without a time. The columns' DESCRIPTIONs say so.
- **Item 3.** The placeholder picture numbers ``0000Z1+000`` and ``0000Z2+000`` become
  ``UNK``.
- **Item 4.** ``EXPOSURE_DURATION`` takes the VICAR header's value for the images listed
  in ``VGISS_xxxx_exposure_images.txt``, where the index differs from it: the 11
  calibration-plaque images and ``C4070710``. The other 796 listed images, whose labels
  cut the exposure short, are already whole in the table once it is read nine bytes
  wide (item 1). The supplement rows of the 11 plaque images start one header exposure
  before ``STOP_TIME``, by the rule the table follows in its other rows: the exposure is
  cut to 1/100 s, and ``SPACECRAFT_CLOCK_START_COUNT`` is one FDS line (60 ms) before
  the stop count, and one more per whole 60 ms of exposure.
- **Item 5.** ``UNKNOWN`` becomes ``UNK``, as the labels write it, in ``IMAGE_ID`` and
  ``EARTH_RECEIVED_TIME``.
- **Not in the issue.** ``C4388816`` (VGISS_6212) gives ``IMAGE_TIME`` = ``UNK``, where
  its label gives 1981-08-22T05:29:35, which is its ``STOP_TIME`` in the supplement cut
  to the second, as every other row's is. It is the only row whose ``STOP_TIME`` has no
  hundredths of a second, which is likely why the time was lost. It gets the label's.

``IMAGE_ID``, ``IMAGE_TIME`` and ``EARTH_RECEIVED_TIME`` declare ``NULL_CONSTANT =
"UNK"``. The values of items 2 and 4 are pinned in ``VGISS_xxxx_index_values.csv`` and
``VGISS_xxxx_supplement_values.csv``, which ``VGISS_xxxx_pinned.py`` writes.

Every table is checked before it is written: the changes must lie only in the named
columns and in the expected numbers of rows, no row may move, be added or removed, no
byte between fields may change, and each cumulative table must still match its volumes
wherever it did before.

Usage::

    python scripts/corrections/VGISS_xxxx.py METADATA OUTPUT [--volumes V ...] [--check]

where METADATA is the metadata directory holding VGISS_5xxx to VGISS_8xxx. The corrected
tables are written to OUTPUT/VGISS_nxxx/VGISS_nnnn/. With ``--check``, nothing is
written and only the counts are reported.
"""
import argparse
import datetime
import re
import textwrap
from collections import Counter
from decimal import ROUND_DOWN, Decimal
from pathlib import Path

from metadata_tools.index_support.correct import (
    FixedTable,
    LabelEdit,
    ValueCorrection,
    apply_rules,
    apply_value_corrections,
    compare_tables,
    read_corrections,
    substitute,
)

INDEX_VALUES = Path(__file__).with_name('VGISS_xxxx_index_values.csv')
SUPPLEMENT_VALUES = Path(__file__).with_name('VGISS_xxxx_supplement_values.csv')
COLLECTIONS = ('VGISS_5xxx', 'VGISS_6xxx', 'VGISS_7xxx', 'VGISS_8xxx')
KINDS = ('raw_image_index', 'supplemental_index')
VOLUME_KEY = ('FILE_SPECIFICATION_NAME',)
CUMULATIVE_KEY = ('VOLUME_NAME', 'FILE_SPECIFICATION_NAME')

# Item 1, and the null of items 2, 3 and 5
INDEX_LABEL_EDITS = [
    LabelEdit('BYTES', 'set', value='9', column='EXPOSURE_DURATION'),
    *[LabelEdit('NULL_CONSTANT', 'insert', value='"UNK"', column=c, after='FORMAT')
      for c in ('IMAGE_ID', 'IMAGE_TIME', 'EARTH_RECEIVED_TIME')],
]

# Item 2
COMPUTED = ('C2783018, C2783021, C2929725, C3214656, C3214657, C3214709, C3214710, '
            'C3215613, C3215623, C3833325, C3833330, C3940251, C3940254, C3940530, '
            'C3940532 and C3940533')
TIME_NOTE = (
    f' For the dark frames {COMPUTED}, whose labels give no time, the time is that of '
    'the clock stop count, from the Voyager clock kernel. It is typically within a few '
    'seconds of the true time, but in the modes of some of these frames a few counts '
    'follow the shutter by minutes. C4070710 gives none, as the delay between its '
    'shutter and its clock count is not known.')
# Item 4: the plaque images, whose supplement rows start one header exposure before the stop
PLAQUE_IMAGES = ('C1565616', 'C1565618', 'C1565620', 'C1565622', 'C1565630', 'C1565632',
                 'C1565634', 'C1565644', 'C1565702', 'C1565704', 'C1565706')
PLAQUE = ', '.join(PLAQUE_IMAGES[:-1]) + ' and ' + PLAQUE_IMAGES[-1]
REASON_PLAQUE = ("260-4: one exposure before the stop, the exposure the VICAR header "
                 "gives, as Rob's review of #218 asks")
FDS_LINE = Decimal('0.06')  # seconds
FDS_LINES = 800             # in one FDS minute
DESCRIPTION_NOTES = {
    'raw_image_index': {'IMAGE_TIME': TIME_NOTE},
    'supplemental_index': {
        'STOP_TIME': TIME_NOTE,
        'START_TIME': (f' For the dark frames {COMPUTED}, it is one exposure before the '
                       'STOP_TIME computed from the clock count; C4070710 gives none. For '
                       f'the calibration-plaque images {PLAQUE}, it is one exposure '
                       'before the STOP_TIME, the exposure their VICAR headers give.'),
    },
}

# Not in the issue: a time the raw image index lost, by (volume, file, old, new).
LOST_TIME = ('VGISS_6212', 'DATA/C43888XX/C4388816_RAW.LBL', 'UNK', '1981-08-22T05:29:35')

# Items 3 and 5
PLACEHOLDERS = {'0000Z1+000': 'UNK', '0000Z2+000': 'UNK', 'UNKNOWN': 'UNK'}

ALLOWED = {'raw_image_index': {'EXPOSURE_DURATION', 'IMAGE_TIME', 'IMAGE_ID',
                               'EARTH_RECEIVED_TIME'},
           'supplemental_index': {'START_TIME', 'STOP_TIME', 'SPACECRAFT_CLOCK_START_COUNT'}}

# The number of rows each column changes in, summed over the volumes of each collection;
# each cumulative must change the same. Over the four: 13 exposures (the 11 plaque images,
# C4070710, and C3940530 of item 2), 16 times and C4388816's, 284 IMAGE_IDs (250 UNKNOWN and 34
# placeholders) and 1,524 EARTH_RECEIVED_TIMEs, as the issue counts them. The 796
# exposures that item 4 lists as truncated are whole in the table: only the 7 bytes the
# labels declare (item 1) cut them short.
EXPECTED: dict[str, dict[str, dict[str, int]]] = {
    'VGISS_5xxx': {'raw_image_index': {'EXPOSURE_DURATION': 11, 'IMAGE_ID': 13},
                   'supplemental_index': {'START_TIME': 11,
                                          'SPACECRAFT_CLOCK_START_COUNT': 11}},
    'VGISS_6xxx': {'raw_image_index': {'EXPOSURE_DURATION': 2, 'IMAGE_ID': 21,
                                       'IMAGE_TIME': 16 + 1},
                   'supplemental_index': {'START_TIME': 16, 'STOP_TIME': 16}},
    'VGISS_7xxx': {'raw_image_index': {'EARTH_RECEIVED_TIME': 878, 'IMAGE_ID': 88},
                   'supplemental_index': {}},
    'VGISS_8xxx': {'raw_image_index': {'EARTH_RECEIVED_TIME': 646, 'IMAGE_ID': 162},
                   'supplemental_index': {}},
}


#===============================================================================
def main() -> None:
    """Correct the selected volumes and the cumulatives, check them, and write them."""
    parser = argparse.ArgumentParser(description=__doc__.partition('\n')[0])
    parser.add_argument('metadata', type=Path,
                        help='the metadata directory holding VGISS_5xxx to VGISS_8xxx')
    parser.add_argument('output', type=Path, help='where to write the corrections')
    parser.add_argument('--volumes', nargs='+', help='volumes to correct (default: all)')
    parser.add_argument('--check', action='store_true', help='report only; write nothing')
    args = parser.parse_args()
    if args.output.resolve().is_relative_to(args.metadata.resolve()):
        parser.error('the output directory must not be in the metadata directory')

    found = {p.name: p.parent.name for c in COLLECTIONS
             for p in (args.metadata / c).glob('VGISS_[5-8][0-9][0-9][0-9]')}
    volumes = args.volumes or sorted(found)
    unknown = sorted(set(volumes) - set(found))
    if len(unknown) > 0:
        parser.error(f'not in the metadata directory: {unknown}')

    corrected: dict[str, dict[str, FixedTable]] = {}
    totals: dict[str, dict[str, Counter[str]]] = {
        c: {k: Counter() for k in KINDS} for c in COLLECTIONS}
    for volume in sorted(volumes, key=lambda v: (v.endswith('999'), v)):
        collection = found[volume]
        cumulative = volume.endswith('999')
        corrected[volume] = {}
        changes = {}
        for kind in KINDS:
            corrected[volume][kind], changes[kind] = correct(
                args.metadata / collection / volume / f'{volume}_{kind}.lbl', volume, kind)
        _report(volume, changes)
        if cumulative:
            check_cumulative(args.metadata, collection, volume, corrected)
            if args.volumes is None:
                _check_counts(volume, changes, totals[collection], EXPECTED[collection])
        else:
            for kind in KINDS:
                totals[collection][kind].update(changes[kind])

    if args.check:
        print('--check: nothing written')
        return
    for volume, tables in corrected.items():
        directory = args.output / found[volume] / volume
        directory.mkdir(parents=True, exist_ok=True)
        for kind, table in tables.items():
            table.write(directory / f'{volume}_{kind}.lbl')
        print(f'wrote {directory}')


#===============================================================================
def correct(path: Path, volume: str, kind: str) -> tuple[FixedTable, Counter[str]]:
    """Correct one table and check the result.

    Parameters:
        path: The table's label.
        volume: The volume ID, or the cumulative's.
        kind: ``raw_image_index`` or ``supplemental_index``.

    Returns:
        The corrected table, and the number of rows changed in each column.

    Raises:
        ValueError: If a correction cannot be made as named, or the result fails a check.
    """
    cumulative = volume.endswith('999')
    key_columns = CUMULATIVE_KEY if cumulative else VOLUME_KEY
    before = FixedTable.read(path, key_columns=key_columns)
    table = FixedTable.read(path, key_columns=key_columns)
    edits = []
    if kind == 'raw_image_index':
        # The table is compared with the original read at the corrected width
        before.edit_label(INDEX_LABEL_EDITS[:1])
        edits += INDEX_LABEL_EDITS
    edits += [LabelEdit('DESCRIPTION', 'set', column=column,
                        value=_wrapped(table.label, column, note))
              for column, note in DESCRIPTION_NOTES[kind].items()]
    table.edit_label(edits)

    # The corrections pinned for this volume, or for the cumulative's collection; a row
    # missing from the table is refused.
    def ours(correction_volume: str) -> bool:
        return (correction_volume.startswith(volume[:7]) if cumulative
                else correction_volume == volume)

    values = INDEX_VALUES if kind == 'raw_image_index' else SUPPLEMENT_VALUES
    apply_value_corrections(table, [c for c in read_corrections(values,
                                                                cumulative=cumulative)
                                    if ours(c.volume)])
    if kind == 'supplemental_index':
        exposures = [c for c in read_corrections(INDEX_VALUES, cumulative=cumulative)
                     if ours(c.volume) and Path(c.key[-1]).name[:8] in PLAQUE_IMAGES]
        apply_value_corrections(table, [s for c in exposures
                                        for s in _plaque_start(table, c)])
    if kind == 'raw_image_index':
        (time_volume, name, old, new) = LOST_TIME
        key = (time_volume, name) if cumulative else (name,)
        if ours(time_volume):
            apply_value_corrections(table, [ValueCorrection(
                key=key, column='IMAGE_TIME', old=old, new=new, volume=time_volume,
                reason="the label's IMAGE_TIME, lost from the index")])
        apply_rules(table, [substitute('260-3/5 IMAGE_ID', 'IMAGE_ID', PLACEHOLDERS),
                            substitute('260-5 ERT', 'EARTH_RECEIVED_TIME',
                                       {'UNKNOWN': 'UNK'})])

    changes = compare_tables(before, table)
    problems = []
    if changes.outside != 0:
        problems.append(f'{changes.outside} rows changed between fields')
    if changes.added or changes.removed or changes.moved:
        problems.append('rows were added, removed or moved')
    extra = sorted(set(changes.fields) - ALLOWED[kind])
    if len(extra) > 0:
        problems.append(f'unexpected columns changed: {extra}')
    if len(problems) > 0:
        raise ValueError(f'{volume} {kind}: ' + '; '.join(problems))
    return table, changes.fields


#===============================================================================
def _plaque_start(table: FixedTable, exposure: ValueCorrection) -> list[ValueCorrection]:
    """A plaque image's start time and count, one header exposure before its stop.

    As in the table's other rows, the exposure is cut to 1/100 s for the time, and the
    start count is one line before the stop count and one more per whole line of
    exposure.

    Raises:
        ValueError: If the stop count is not at the first line of an FDS minute, as the
            rule is only checked there.
    """
    i = table.key_map()[exposure.key]
    seconds = Decimal(exposure.new)
    stop = datetime.datetime.fromisoformat(table.field(i, 'STOP_TIME')[0])
    cut = seconds.quantize(Decimal('0.01'), rounding=ROUND_DOWN)
    start = (stop - datetime.timedelta(seconds=float(cut))).isoformat(timespec='milliseconds')
    mod16, mod60, line = (int(n) for n in
                          table.field(i, 'SPACECRAFT_CLOCK_STOP_COUNT')[0].split(':'))
    if line != 1:
        raise ValueError(f'{exposure.key}: the stop count is not at line 1')
    # Lines from the start of the count, the first line of each FDS minute being 0
    lines = (mod16 * 60 + mod60) * FDS_LINES - 1 - int(seconds // FDS_LINE)
    count = (f'{lines // (60 * FDS_LINES):05d}:{lines // FDS_LINES % 60:02d}:'
             f'{lines % FDS_LINES + 1:03d}')
    def change(column: str, new: str) -> ValueCorrection:
        return ValueCorrection(key=exposure.key, column=column,
                               old=table.field(i, column)[0], new=new,
                               volume=exposure.volume, reason=REASON_PLAQUE)
    return [change('START_TIME', start[:-1]),
            change('SPACECRAFT_CLOCK_START_COUNT', count)]


#===============================================================================
def _wrapped(label: str, column: str, note: str) -> str:
    """The column's DESCRIPTION with a note added, the original lines kept as they are.

    The note starts a new line and is wrapped as the label wraps its descriptions:
    continuation lines at the first column, none past column 78.
    """
    block = re.search(r'NAME\s*=\s*' + column + r'\s.*?^\s*DESCRIPTION\s*=\s*"(.*?)"',
                      label, flags=re.S | re.M)
    if block is None:
        raise ValueError(f'{column} has no DESCRIPTION')
    original = block.group(1).replace('\r', '')
    return '"' + original + '\n' + '\n'.join(textwrap.wrap(note.strip() + '"', 78))


#===============================================================================
def check_cumulative(metadata: Path, collection: str, cumulative_id: str,
                     corrected: dict[str, dict[str, FixedTable]]) -> None:
    """Check that a cumulative's tables still match each corrected volume of its
    collection.

    Every cumulative row that was identical to its volume's row before must be identical
    after.

    Raises:
        ValueError: If a row that matched its volume no longer does.
    """
    for kind in KINDS:
        cumulative = corrected[cumulative_id][kind]
        before = FixedTable.read(metadata / collection / cumulative_id /
                                 f'{cumulative_id}_{kind}.lbl', key_columns=CUMULATIVE_KEY)
        positions = cumulative.key_map()
        checked = 0
        for volume, tables in corrected.items():
            if volume.endswith('999') or volume[:7] != cumulative_id[:7]:
                continue
            table = tables[kind]
            original = FixedTable.read(metadata / collection / volume /
                                       f'{volume}_{kind}.lbl', key_columns=VOLUME_KEY)
            for i, (name,) in enumerate(table.keys()):
                j = positions[(volume, name)]
                if before.rows[j] == original.rows[i]:
                    checked += 1
                    if cumulative.rows[j] != table.rows[i]:
                        raise ValueError(f'{cumulative_id} {kind} no longer matches '
                                         f'{volume} for {name}')
        print(f'{cumulative_id} {kind}: {checked} rows still match their volumes')


#===============================================================================
def _check_counts(cumulative: str, changes: dict[str, Counter[str]],
                  totals: dict[str, Counter[str]],
                  expected: dict[str, dict[str, int]]) -> None:
    """Check a cumulative's counts against its volumes' and the expected ones.

    Raises:
        ValueError: If a count differs.
    """
    for kind in KINDS:
        if changes[kind] != totals[kind]:
            raise ValueError(f'{cumulative} {kind} changes {dict(changes[kind])}; its '
                             f'volumes {dict(totals[kind])}')
        if dict(changes[kind]) != expected[kind]:
            raise ValueError(f'{cumulative} {kind} changes {dict(changes[kind])}; '
                             f'expected {expected[kind]}')
    print(f'{cumulative}: counts match the volumes and the expected numbers')


#===============================================================================
def _report(volume: str, changes: dict[str, Counter[str]]) -> None:
    """Print the number of rows changed in each column of one volume's tables."""
    parts = [f'{kind.split("_")[0]} {column} {n}' for kind in KINDS
             for column, n in sorted(changes[kind].items())]
    print(f'{volume}: ' + (', '.join(parts) or 'no changes'))


if __name__ == '__main__':
    main()
