################################################################################
# scripts/corrections/NHxxLO_xxxx.py - Correct the New Horizons LORRI index tables.
################################################################################
"""Correct the New Horizons LORRI index tables, the 14 volumes and the two cumulatives.

Applies the items of SETI/rms-data-projects#262 that fit the tables as they are, as
settled in the answers on the issue, to each volume's ``NHnnLO_nnnn_index.tab`` and
``NHnnLO_nnnn_supplemental_index.tab`` and to the cumulative NHxxLO_1999 and NHxxLO_2999.
The supplement gives each product's ``TARGET_NAME`` and ``PRODUCT_CREATION_TIME`` as its
label does, and is the source of both.

Corrections:

- **Item 1.** The index of NHJULO_1001 and NHxxLO_1999 takes the supplement's row order,
  which is file order: ``lor_0035089864_0x632_eng`` moves from the end to row 679.
- **Item 2.** The index's ``TARGET_NAME`` gives the three names it cut short in full
  (432 rows of NHPELO), and ``STAR`` where it gave the pipeline's guess ``M 7`` (106
  rows of NHPCLO).
- **Item 3.** The index's ``PRODUCT_CREATION_TIME`` is the label's, a date and time, in
  every row: in 8 volumes the date differs, and in all 14 the index gave a date alone.
  The column is declared a TIME, as in the supplement, not a DATE.
- **Item 4.** In the supplement, each column of a vector, distance or quaternion that
  the product label gives as ``"N/A"`` takes a fill value that is never real, in place of
  0: ``-999.00`` in the ``F14.2`` positions and distances, ``-99.9999`` in the ``F8.4``
  velocities, and ``-9.0000000000`` in the ``F13.10`` quaternion. No label gives
  ``SC_EARTH_VELOCITY_VECTOR``, so its three columns take the fill in every row. Every
  one of these columns declares its fill as its ``NULL_CONSTANT``, and none declares 0.
- **Item 5.** The supplement's ``QUATERNIAN_1`` to ``_4`` are renamed ``QUATERNION_1`` to
  ``_4``.
- **Item 6.** The supplement's ``SEQUENCE_ID`` is the label's, and its
  ``EXPOSURE_DURATION`` is the label's to 0.1 ms, declared ``F7.4``. Both tables'
  ``TARGET_NAME`` DESCRIPTIONs say that the moons of Jupiter are named without the
  labels' ``J<n>`` prefix, which OPUS relies on.

The label values of items 4 and 6 are pinned in ``NHxxLO_xxxx_label_values.csv``, which
``NHxxLO_xxxx_label_values.py`` writes from the product labels, so this run reads no
product label.

Every table is checked before it is written: the changes must lie only in the named
columns and in the expected numbers of rows, no row may be added or removed and only the
index rows of item 1 may move, no byte between fields may change, both tables must then
name the same product in every row, and each cumulative table must still match its
volumes wherever it did before.

Usage::

    python scripts/corrections/NHxxLO_xxxx.py METADATA OUTPUT [--volumes V ...] [--check]

where METADATA is the NHxxLO_xxxx directory of the metadata tree. The corrected tables
are written to OUTPUT/NHnnLO_nnnn/. With ``--check``, nothing is written and only the
counts are reported.
"""
import argparse
import dataclasses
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
    read_corrections,
    reorder_rows,
)

KEY = ('VOLUME_ID', 'FILE_SPECIFICATION_NAME')
CUMULATIVES = {'NHxxLO_1999': '1001', 'NHxxLO_2999': '2001'}
KINDS = ('index', 'supplemental_index')

# Item 1
OUT_OF_STEP = {'NHJULO_1001', 'NHxxLO_1999'}
# Every table these corrections were written for: a default run must find exactly these.
VOLUMES = ({f'NH{m}LO_{s}' for m in ('JU', 'K2', 'KC', 'KE', 'LA', 'PC', 'PE')
            for s in CUMULATIVES.values()} | set(CUMULATIVES))

# Item 2: the names the index cut short or guessed, and the label's.
TARGETS = {
    '50000 QUAOAR (2002 LM)': '50000 QUAOAR (2002 LM60)',
    '28978 IXION (2001 KX7)': '28978 IXION (2001 KX76)',
    'ASTEROID 307261 (2002)': 'ASTEROID 307261 (2002 MS4)',
    'M 7': 'STAR',
}

# Item 3: the index declares the column as the supplement does, a time.
CREATION_EDITS = [
    LabelEdit('DATA_TYPE', 'set', value='TIME', column='PRODUCT_CREATION_TIME'),
    LabelEdit('DESCRIPTION', 'set', column='PRODUCT_CREATION_TIME',
              value='"This parameter provides the date and time the data label\n'
                    'was created."'),
]

# Item 5
RENAMES = [LabelEdit('NAME', 'set', value=f'QUATERNION_{n}', column=f'QUATERNIAN_{n}')
           for n in range(1, 5)]

# Item 4: the fill value written for "N/A", by the column's FORMAT, and the columns that
# declare it. SC_EARTH_VELOCITY_VECTOR, which no label gives, is filled in every row.
LABEL_VALUES = Path(__file__).with_name('NHxxLO_xxxx_label_values.csv')
FILLS = {'F14.2': ('-999.00', '-999.'), 'F8.4': ('-99.9999', '-99.9999'),
         'F13.10': ('-9.0000000000', '-9.')}
EARTH_VELOCITY = [f'SC_EARTH_VELOCITY_VECTOR_{c}' for c in 'XYZ']
NULL_COLUMNS = (
    [f'{v}_{c}' for v in ('SC_TARGET_POSITION_VECTOR', 'SC_TARGET_VELOCITY_VECTOR')
     for c in 'XYZ']
    + ['TARGET_CENTER_DISTANCE']
    + [f'{v}_{c}' for v in ('TARGET_SUN_POSITION_VECTOR', 'TARGET_SUN_VELOCITY_VECTOR')
       for c in 'XYZ']
    + ['SOLAR_DISTANCE']
    + [f'{v}_{c}' for v in ('SC_SUN_POSITION_VECTOR', 'SC_SUN_VELOCITY_VECTOR')
       for c in 'XYZ']
    + ['SPACECRAFT_SOLAR_DISTANCE']
    + [f'SC_EARTH_POSITION_VECTOR_{c}' for c in 'XYZ'] + EARTH_VELOCITY
    + ['SC_GEOCENTRIC_DISTANCE']
    + [f'QUATERNIAN_{n}' for n in range(1, 5)])
# The supplement columns items 4 and 6 may change.
SUPPLEMENT_COLUMNS = (set(NULL_COLUMNS) | {c.replace('QUATERNIAN', 'QUATERNION')
                                           for c in NULL_COLUMNS}
                      | {'SEQUENCE_ID', 'EXPOSURE_DURATION'})
EARTH_NOTE = ' No product label gives this vector; every row gives the null constant.'
REASON_EARTH = '262-4: no label gives SC_EARTH_VELOCITY_VECTOR'
# The reasons of the pinned label values, which the CSV leaves empty, by column.
REASON_SEQUENCE = "262-6: the label's SEQUENCE_ID"
REASON_EXPOSURE = "262-6: the label's EXPOSURE_DURATION, to 0.1 ms"
REASON_MISSING = '262-4: the label gives N/A'

# Item 6
TARGET_NOTE = (" The moons of Jupiter are named without the 'J<n> ' prefix that their "
               "product labels give, for example IO for 'J1 IO'.")

# The number of rows each column changes in, over each cumulative; each must equal the
# sum over its volumes.
# The columns of the rows whose labels give no target geometry.
TARGET_GEOMETRY = NULL_COLUMNS[:14]


def _supplement_expected(rows: int, targetless: int, quaternions: int) -> dict[str, int]:
    """The supplement changes of a cumulative of `rows` rows."""
    return ({'EXPOSURE_DURATION': rows, 'SEQUENCE_ID': 991}
            | dict.fromkeys(EARTH_VELOCITY, rows)
            | dict.fromkeys(TARGET_GEOMETRY, targetless)
            | {f'QUATERNION_{n}': quaternions for n in range(1, 5)})


EXPECTED = {
    'NHxxLO_1999': {'index': {'PRODUCT_CREATION_TIME': 21753, 'TARGET_NAME': 269},
                    'supplemental_index': _supplement_expected(21753, 2636, 24)},
    'NHxxLO_2999': {'index': {'PRODUCT_CREATION_TIME': 21688, 'TARGET_NAME': 269},
                    'supplemental_index': _supplement_expected(21688, 2571, 24)},
}


#===============================================================================
def main() -> None:
    """Correct the selected volumes and the cumulatives, check them, and write them."""
    parser = argparse.ArgumentParser(description=__doc__.partition('\n')[0])
    parser.add_argument('metadata', type=Path, help='the metadata NHxxLO_xxxx directory')
    parser.add_argument('output', type=Path, help='where to write the corrections')
    parser.add_argument('--volumes', nargs='+', help='volumes to correct (default: all)')
    parser.add_argument('--check', action='store_true', help='report only; write nothing')
    args = parser.parse_args()
    if args.output.resolve().is_relative_to(args.metadata.resolve()):
        parser.error('the output directory must not be in the metadata directory')

    found = sorted(p.name for p in args.metadata.glob('NH*LO_[12]*'))
    if args.volumes is None and set(found) != VOLUMES:
        parser.error(f'the metadata directory lacks {sorted(VOLUMES - set(found))}, '
                     f'and has these unknown ones: {sorted(set(found) - VOLUMES)}')
    volumes = args.volumes or found
    unknown = sorted(set(volumes) - set(found))
    if len(unknown) > 0:
        parser.error(f'not in the metadata directory: {unknown}')
    for cumulative, series in CUMULATIVES.items():
        # A cumulative is checked against every volume of its series, so it needs them.
        needed = {v for v in VOLUMES if v.endswith(series)}
        if cumulative in volumes and not needed <= set(volumes):
            parser.error(f'{cumulative} can be corrected only with every volume of its '
                         f'series: {sorted(needed - set(volumes))}')

    corrected: dict[str, dict[str, FixedTable]] = {}
    totals = {c: {k: Counter[str]() for k in KINDS} for c in CUMULATIVES}
    reordered = set()
    for volume in sorted(volumes, key=lambda v: (v in CUMULATIVES, v)):
        index, supplement, changes, moved = correct(args.metadata, volume)
        corrected[volume] = {'index': index, 'supplemental_index': supplement}
        if moved:
            reordered.add(volume)
        _report(volume, changes, moved)
        if volume in CUMULATIVES:
            check_cumulative(args.metadata, volume, corrected)
            if args.volumes is None:
                _check_counts(volume, changes, totals[volume])
        else:
            for cumulative, series in CUMULATIVES.items():
                if volume.endswith(series):
                    for kind in KINDS:
                        totals[cumulative][kind].update(changes[kind])

    if reordered != OUT_OF_STEP & set(volumes):
        raise ValueError(f'reordered {sorted(reordered)}; the issue names '
                         f'{sorted(OUT_OF_STEP & set(volumes))}')

    if args.check:
        print('--check: nothing written')
        return
    for volume, tables in corrected.items():
        directory = args.output / volume
        directory.mkdir(parents=True, exist_ok=True)
        for kind, table in tables.items():
            table.write(directory / f'{volume}_{kind}.lbl')
        print(f'wrote {directory}')


#===============================================================================
def correct(metadata: Path, volume: str) -> tuple[FixedTable, FixedTable,
                                                  dict[str, Counter[str]], bool]:
    """Correct one volume's index and supplement and check them.

    Returns:
        The corrected index and supplement, the number of rows changed in each column of
        each, and whether the index's rows were reordered.

    Raises:
        ValueError: If a correction cannot be made as named, or the result fails a check.
    """
    paths = {kind: metadata / volume / f'{volume}_{kind}.lbl' for kind in KINDS}
    before = {kind: FixedTable.read(path, key_columns=KEY) for kind, path in paths.items()}
    index = FixedTable.read(paths['index'], key_columns=KEY)
    supplement = FixedTable.read(paths['supplemental_index'], key_columns=KEY)

    # Item 1
    moved = reorder_rows(index, supplement.keys()) > 0

    # Items 4 and 6, before the renames of item 5
    apply_value_corrections(supplement, _supplement_corrections(supplement, volume))

    # Items 4, 5 and 6
    supplement.edit_label(_null_edits(supplement)
                          + [LabelEdit('FORMAT', 'set', value='"F7.4"',
                                       column='EXPOSURE_DURATION')]
                          + [_note(supplement, c, EARTH_NOTE) for c in EARTH_VELOCITY]
                          + RENAMES + [_target_note(supplement)])
    index.edit_label(CREATION_EDITS + [_target_note(index)])

    # Items 2 and 3
    corrections = []
    for i in range(len(index.rows)):
        old = index.field(i, 'TARGET_NAME')[0]
        new = supplement.field(i, 'TARGET_NAME')[0]
        if old != new:
            if TARGETS.get(old) != new:
                raise ValueError(f'{volume} {index.key(i)}: the index gives {old!r} and '
                                 f'the supplement {new!r}')
            corrections.append(ValueCorrection(key=index.key(i), column='TARGET_NAME',
                                               old=old, new=new,
                                               reason="262-2: the label's TARGET_NAME"))
        old = index.field(i, 'PRODUCT_CREATION_TIME')[0]
        new = supplement.field(i, 'PRODUCT_CREATION_TIME')[0]
        if old != new:
            corrections.append(ValueCorrection(
                key=index.key(i), column='PRODUCT_CREATION_TIME', old=old, new=new,
                reason="262-3: the label's PRODUCT_CREATION_TIME"))
    apply_value_corrections(index, corrections)

    changes = {
        'index': _check(volume, 'index', before['index'], index,
                        {'TARGET_NAME', 'PRODUCT_CREATION_TIME'},
                        may_move=volume in OUT_OF_STEP),
        'supplemental_index': _check(volume, 'supplemental_index',
                                     before['supplemental_index'], supplement,
                                     SUPPLEMENT_COLUMNS, may_move=False),
    }
    if index.keys() != supplement.keys():
        raise ValueError(f'{volume}: the index and the supplement are not in step')
    return index, supplement, changes, moved


#===============================================================================
def _supplement_corrections(supplement: FixedTable,
                            volume: str) -> list[ValueCorrection]:
    """Items 4 and 6: the supplement's corrections from the pinned label values, with
    the fill value for "N/A", and the fill of SC_EARTH_VELOCITY_VECTOR in every row.

    A volume takes the values pinned for it, and a cumulative those of its series, so a
    pinned row missing from the table is refused.
    """
    series = CUMULATIVES.get(volume)
    corrections = []
    for c in read_corrections(LABEL_VALUES, cumulative=True):
        if (c.volume.endswith(series) if series else c.volume == volume):
            if c.new == 'N/A':
                c = dataclasses.replace(c, new=_fill(supplement, c.column)[0],
                                        reason=REASON_MISSING)
            elif c.column == 'SEQUENCE_ID':
                c = dataclasses.replace(c, reason=REASON_SEQUENCE)
            elif c.column == 'EXPOSURE_DURATION':
                c = dataclasses.replace(c, reason=REASON_EXPOSURE)
            else:
                raise ValueError(f'{LABEL_VALUES.name}: no reason for {c.column}')
            corrections.append(c)
    for i in range(len(supplement.rows)):
        for column in EARTH_VELOCITY:
            corrections.append(ValueCorrection(
                key=supplement.key(i), column=column, old='0.0000',
                new=_fill(supplement, column)[0], reason=REASON_EARTH))
    return corrections


#===============================================================================
def _fill(table: FixedTable, column: str) -> tuple[str, str]:
    """Item 4: a column's fill value, as written and as declared."""
    fmt = table.columns[column].fmt
    if fmt not in FILLS:
        raise ValueError(f'{column} has the FORMAT {fmt}, which has no fill value')
    return FILLS[fmt]


#===============================================================================
def _null_edits(table: FixedTable) -> list[LabelEdit]:
    """Item 4: the edits that declare each column's fill as its NULL_CONSTANT."""
    edits = []
    for column in NULL_COLUMNS:
        value = _fill(table, column)[1]
        if re.search(r'^\s*NULL_CONSTANT\s*=', _column_block(table, column), re.M):
            edits.append(LabelEdit('NULL_CONSTANT', 'set', value=value, column=column))
        else:
            edits.append(LabelEdit('NULL_CONSTANT', 'insert', value=value, column=column,
                                   after='FORMAT'))
    return edits


#===============================================================================
def _column_block(table: FixedTable, column: str) -> str:
    """The text of a column's COLUMN object in the label."""
    block = re.search(rf'^\s*NAME\s*=\s*{column}\s*$(.*?)^\s*END_OBJECT',
                      table.label, flags=re.S | re.M)
    if block is None:
        raise ValueError(f'the label has no column {column}')
    return block.group(1)


#===============================================================================
def _note(table: FixedTable, column: str, note: str) -> LabelEdit:
    """The edit that adds a note to a column's DESCRIPTION.

    The original lines are kept as they are; the note starts a new line, wrapped as the
    labels wrap their descriptions, from the first column to column 78 at most.
    """
    block = re.search(rf'NAME\s*=\s*{column}\s.*?^\s*DESCRIPTION\s*=\s*"(.*?)"',
                      table.label, flags=re.S | re.M)
    if block is None:
        raise ValueError(f'{column} has no DESCRIPTION')
    value = ('"' + block.group(1).replace('\r', '') + '\n'
             + '\n'.join(textwrap.wrap(note.strip() + '"', 78)))
    return LabelEdit('DESCRIPTION', 'set', value=value, column=column)


#===============================================================================
def _target_note(table: FixedTable) -> LabelEdit:
    """Item 6: the edit that adds the note on the moons of Jupiter to TARGET_NAME."""
    return _note(table, 'TARGET_NAME', TARGET_NOTE)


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
def check_cumulative(metadata: Path, cumulative_id: str,
                     corrected: dict[str, dict[str, FixedTable]]) -> None:
    """Check that a cumulative's tables still match each corrected volume of its series.

    Every cumulative row that was identical to its volume's row before must be identical
    after.

    Raises:
        ValueError: If a row that matched its volume no longer does.
    """
    series = CUMULATIVES[cumulative_id]
    for kind in KINDS:
        cumulative = corrected[cumulative_id][kind]
        before = FixedTable.read(metadata / cumulative_id / f'{cumulative_id}_{kind}.lbl',
                                 key_columns=KEY)
        positions = cumulative.key_map()
        old_positions = before.key_map()
        checked = 0
        for volume, tables in corrected.items():
            if volume in CUMULATIVES or not volume.endswith(series):
                continue
            table = tables[kind]
            original = FixedTable.read(metadata / volume / f'{volume}_{kind}.lbl',
                                       key_columns=KEY)
            original_positions = original.key_map()
            for i, key in enumerate(table.keys()):
                if before.rows[old_positions[key]] == original.rows[original_positions[key]]:
                    checked += 1
                    if cumulative.rows[positions[key]] != table.rows[i]:
                        raise ValueError(f'{cumulative_id} {kind} no longer matches '
                                         f'{volume} for {key}')
        print(f'{cumulative_id} {kind}: {checked} rows still match their volumes')


#===============================================================================
def _check_counts(cumulative: str, changes: dict[str, Counter[str]],
                  totals: dict[str, Counter[str]]) -> None:
    """Check a cumulative's counts against its volumes' and the expected ones.

    Raises:
        ValueError: If a count differs.
    """
    for kind in KINDS:
        if changes[kind] != totals[kind]:
            raise ValueError(f'{cumulative} {kind} changes {dict(changes[kind])}; its '
                             f'volumes {dict(totals[kind])}')
        if dict(changes[kind]) != EXPECTED[cumulative][kind]:
            raise ValueError(f'{cumulative} {kind} changes {dict(changes[kind])}; '
                             f'expected {EXPECTED[cumulative][kind]}')
    print(f'{cumulative}: counts match the volumes and the expected numbers')


#===============================================================================
def _report(volume: str, changes: dict[str, Counter[str]], moved: bool) -> None:
    """Print the number of rows changed in each column of one volume's tables."""
    parts = [f'{kind.split("_")[0]} {column} {n}' for kind in KINDS
             for column, n in sorted(changes[kind].items())]
    if moved:
        parts.insert(0, 'index reordered')
    print(f'{volume}: ' + (', '.join(parts) or 'no changes'))


if __name__ == '__main__':
    main()
