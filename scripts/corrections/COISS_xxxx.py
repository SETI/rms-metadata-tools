################################################################################
# scripts/corrections/COISS_xxxx.py - Correct the Cassini ISS index tables.
################################################################################
"""Correct the Cassini ISS index tables, COISS_1001 to COISS_2116 and the cumulatives.

Applies the items of SETI/rms-data-projects#253 that need no further decision to each
volume's ``COISS_nnnn_index.tab`` and its label, and the same corrections to the
cumulative ``COISS_1999`` and ``COISS_2999``.

Corrections:

- **Item 1.** Clock counts that lost their trailing zeros get them back: ``.12``
  becomes ``.120`` and a count with no point gets ``.000``, as the labels write them
  (1,016 start and 914 stop counts).
- **Item 5.** ``BIAS_STRIP_MEAN`` and ``DARK_STRIP_MEAN`` no longer declare 0, a real
  value, as their ``NULL_CONSTANT``; nor do ``EMISSION_ANGLE`` and ``INCIDENCE_ANGLE``.
  ``COMMAND_FILE_NAME``'s ``NULL_CONTANT`` is spelled ``NULL_CONSTANT``. In rows with no
  target geometry (``PHASE_ANGLE`` -1e32), an ``EMISSION_ANGLE``, ``INCIDENCE_ANGLE``,
  ``CENTER_LATITUDE`` or ``CENTER_LONGITUDE`` of 0 becomes -1e32, the columns' declared
  fill. ``INST_CMPRS_RATE``'s two null constants are left as they are: each table
  declares the one it writes.
- **Item 7.** Provisional and misspelled target names become the official ones, except
  ``K07S4``, which is held: its images point at Anthe, not at the Aegaeon the issue
  gives.
- **Item 8.** Each label names the mission, the instrument host and the instrument.
- **Item 11.** ``N1855753770_1`` (COISS_2108) is ``FULL``, not ``SUM4``. Its geometry
  needs rerunning.
- **Item 12.** ``INST_CMPRS_PARAM`` takes the labels' order: the index's second,
  fourth, first and third elements. A permutation cannot be recognized once applied, so
  every input table must match the checksum pinned in ``COISS_xxxx_inputs.sha256``;
  the script refuses to correct a table twice.
- **Item 13.** ``IMAGE_OBSERVATION_TYPE`` lists its members in alphabetical order, the
  order of the labels' sets, and its DESCRIPTION says so.
- **Item 14.** ``MISSION_PHASE_NAME`` is spelled with spaces, as the labels and the
  mission catalog spell it.
- **Item 15.** The COISS_2115 and COISS_2116 labels get the special-value declarations
  of the other labels, taken from COISS_2114's, whose columns they share; item 5 then
  corrects them like every other label.
- **Item 16.** An ``INST_CMPRS_RATIO`` of -999 becomes -1e32, the declared null.

Not done here: items 2, 3 and 4 (the early-cruise clock counts, start times and phases:
2 and 4 need values computed once by a helper and pinned, and 3 is due with them), 6
(the meaning of the ring-radius markers), 9 (the definition of a shutter-disabled
frame's counts), 10 (not an index problem), and ``K07S4`` (item 7).

Every table is checked before it is written: the changes must lie only in the named
columns and in the expected numbers of rows, no row may move, be added or removed, no
byte between fields may change, and each cumulative must still match its volumes
wherever it did before.

Usage::

    python scripts/corrections/COISS_xxxx.py METADATA OUTPUT [--volumes V ...] [--check]

where METADATA is the metadata directory holding COISS_1xxx and COISS_2xxx. The
corrected tables are written to OUTPUT/COISS_nxxx/COISS_nnnn/. With ``--check``,
nothing is written and only the counts are reported.
"""
import argparse
import hashlib
import re
import sys
import textwrap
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
    permute_items,
    sort_members,
    substitute,
)

INPUTS = Path(__file__).with_name('COISS_xxxx_inputs.sha256')
CUMULATIVES = {'COISS_1xxx': 'COISS_1999', 'COISS_2xxx': 'COISS_2999'}
VOLUME_KEY = ('FILE_NAME',)
CUMULATIVE_KEY = ('VOLUME_ID', 'FILE_NAME')
FILL = '-1e+32'
TEMPLATE_VOLUME = 'COISS_2114'
BARE_VOLUMES = ('COISS_2115', 'COISS_2116')

# Item 5
LABEL_EDITS = [
    LabelEdit('NULL_CONSTANT', 'remove', column='BIAS_STRIP_MEAN'),
    LabelEdit('NULL_CONSTANT', 'remove', column='DARK_STRIP_MEAN'),
    LabelEdit('NULL_CONSTANT', 'remove', column='EMISSION_ANGLE'),
    LabelEdit('NULL_CONSTANT', 'remove', column='INCIDENCE_ANGLE'),
    LabelEdit('NULL_CONTANT', 'rename', new_keyword='NULL_CONSTANT',
              column='COMMAND_FILE_NAME'),
]
SPECIAL_KEYWORDS = ('NULL_CONSTANT', 'NULL_CONTANT', 'NOT_APPLICABLE_CONSTANT',
                    'VALID_MINIMUM', 'VALID_MAXIMUM')
ANGLE_COLUMNS = ('EMISSION_ANGLE', 'INCIDENCE_ANGLE', 'CENTER_LATITUDE',
                 'CENTER_LONGITUDE')

# Item 7, less K07S4
TARGETS = {
    'S12_2004': 'S/2004 S 12',
    'SKADI': 'SKATHI',
    'THRYM': 'THRYMR',
    'ERRIAPO': 'ERRIAPUS',
    'S8_2004': 'FORNJOT',
    'S13_2004': 'S/2004 S 13',
    'S14_2004': 'HATI',
    'S18_2004': 'BESTLA',
    'SUTTUNG': 'SUTTUNGR',
}

# Item 8
INSTRUMENT_EDITS = [
    LabelEdit('MISSION_NAME', 'insert', value='"CASSINI-HUYGENS"'),
    LabelEdit('INSTRUMENT_HOST_NAME', 'insert', value='"CASSINI ORBITER"'),
    LabelEdit('INSTRUMENT_HOST_ID', 'insert', value='"CO"'),
    LabelEdit('INSTRUMENT_NAME', 'insert', value='"IMAGING SCIENCE SUBSYSTEM"'),
    LabelEdit('INSTRUMENT_ID', 'insert', value='{"ISSNA", "ISSWA"}'),
]

# Item 11
MODE = ('COISS_2108', 'N1855753770_1.IMG', 'SUM4', 'FULL')

# Item 13
OBSERVATION_TYPE_DESCRIPTION = (
    'The purposes of this image, for example OPNAV, SCIENCE, CALIBRATION, ENGINEERING '
    'and/or SUPPORT. (Comes from the IMAGE_OBSERVATION_TYPE_* keywords in the IOI file '
    'parameter set description.) The image label gives them as a set; this column '
    "lists the set's members, up to five, in alphabetical order, separated by commas.")

# Item 14
PHASES = {
    'APPROACH_SCIENCE': 'APPROACH SCIENCE',
    'SPACE_SCIENCE': 'SPACE SCIENCE',
    'SCIENCE_CRUISE': 'SCIENCE CRUISE',
}

# The number of rows each column changes in, summed over the volumes of each
# collection; each cumulative must change the same.
EXPECTED: dict[str, dict[str, int]] = {
    'COISS_1xxx': {
        'SPACECRAFT_CLOCK_START_COUNT': 44,
        'SPACECRAFT_CLOCK_STOP_COUNT': 5,
        'EMISSION_ANGLE': 8464,
        'INCIDENCE_ANGLE': 8464,
        'CENTER_LATITUDE': 8464,
        'CENTER_LONGITUDE': 8464,
        'INST_CMPRS_PARAM': 3394,
        'IMAGE_OBSERVATION_TYPE': 821,
        'MISSION_PHASE_NAME': 4088,
    },
    'COISS_2xxx': {
        'SPACECRAFT_CLOCK_START_COUNT': 972,
        'SPACECRAFT_CLOCK_STOP_COUNT': 909,
        'CENTER_LONGITUDE': 2094,
        'TARGET_NAME': 344,
        'INSTRUMENT_MODE_ID': 1,
        'INST_CMPRS_PARAM': 23085,
        'IMAGE_OBSERVATION_TYPE': 738,
        'MISSION_PHASE_NAME': 10675,
        'INST_CMPRS_RATIO': 128,
    },
}


#===============================================================================
def main() -> None:
    """Correct the selected volumes and the cumulatives, check them, and write them."""
    parser = argparse.ArgumentParser(description=__doc__.partition('\n')[0])
    parser.add_argument('metadata', type=Path,
                        help='the metadata directory holding COISS_1xxx and COISS_2xxx')
    parser.add_argument('output', type=Path, help='where to write the corrections')
    parser.add_argument('--volumes', nargs='+', help='volumes to correct (default: all)')
    parser.add_argument('--check', action='store_true', help='report only; write nothing')
    args = parser.parse_args()
    if args.output.resolve().is_relative_to(args.metadata.resolve()):
        parser.error('the output directory must not be in the metadata directory')

    found = {p.name: p.parent.name
             for p in args.metadata.glob('COISS_[12]xxx/COISS_[12][0-9][0-9][0-9]')}
    volumes = args.volumes or sorted(found)
    unknown = sorted(set(volumes) - set(found))
    if len(unknown) > 0:
        parser.error(f'not in the metadata directory: {unknown}')

    pinned = _read_checksums(INPUTS)
    template = _special_declarations(args.metadata / 'COISS_2xxx' / TEMPLATE_VOLUME /
                                     f'{TEMPLATE_VOLUME}_index.lbl')

    corrected: dict[str, FixedTable] = {}
    totals: dict[str, Counter[str]] = {c: Counter() for c in CUMULATIVES}
    cumulatives = [v for v in volumes if v in CUMULATIVES.values()]
    for volume in [v for v in volumes if v not in CUMULATIVES.values()]:
        path = args.metadata / found[volume] / volume / f'{volume}_index.lbl'
        _check_input(path, pinned)
        corrected[volume], changes = correct(path, volume, VOLUME_KEY, template)
        totals[found[volume]].update(changes)
        _report(volume, changes)

    for cumulative in cumulatives:
        collection = found[cumulative]
        path = args.metadata / collection / cumulative / f'{cumulative}_index.lbl'
        _check_input(path, pinned)
        corrected[cumulative], changes = correct(path, cumulative, CUMULATIVE_KEY,
                                                 template)
        _report(cumulative, changes)
        check_cumulative(args.metadata, collection, corrected)
        if args.volumes is None:
            _check_counts(cumulative, changes, totals[collection],
                          EXPECTED[collection])

    if args.check:
        print('--check: nothing written')
        return
    for volume, table in corrected.items():
        directory = args.output / found[volume] / volume
        directory.mkdir(parents=True, exist_ok=True)
        table.write(directory / f'{volume}_index.lbl')
        print(f'wrote {directory}')


#===============================================================================
def correct(path: Path, volume: str, key_columns: tuple[str, ...],
            template: dict[str, list[tuple[str, str]]]) -> tuple[FixedTable, Counter[str]]:
    """Correct one index table and check the result.

    Parameters:
        path: The table's label.
        volume: The volume ID, or COISS_1999 or COISS_2999 for a cumulative.
        key_columns: The columns that identify a row.
        template: The special-value declarations of COISS_2114's label, by column.

    Returns:
        The corrected table, and the number of rows changed in each column.

    Raises:
        ValueError: If a correction cannot be made as named, or the result fails a check.
    """
    before = FixedTable.read(path, key_columns=key_columns)
    table = FixedTable.read(path, key_columns=key_columns)
    cumulative = volume in CUMULATIVES.values()

    # Item 15, then items 5, 8 and 13
    if volume in BARE_VOLUMES:
        table.edit_label(_declaration_edits(table, template))
    table.edit_label(LABEL_EDITS + INSTRUMENT_EDITS + [
        LabelEdit('DESCRIPTION', 'set', column='IMAGE_OBSERVATION_TYPE',
                  value=_wrapped(table.label, 'IMAGE_OBSERVATION_TYPE',
                                 OBSERVATION_TYPE_DESCRIPTION))])

    # Item 11
    (mode_volume, mode_file, old, new) = MODE
    key = (mode_volume, mode_file) if cumulative else (mode_file,)
    if volume == mode_volume or (cumulative and key in set(table.keys())):
        apply_value_corrections(table, [ValueCorrection(
            key=key, column='INSTRUMENT_MODE_ID', old=old, new=new,
            reason='253-11: the image label gives FULL', volume=mode_volume)])

    # Item 5: zero angles in rows with no target geometry
    no_geometry = frozenset(table.key(i) for i in range(len(table.rows))
                            if float(table.field(i, 'PHASE_ANGLE')[0]) < -1e31)

    rules: list[Rule] = [
        Rule(name='253-1 start', column='SPACECRAFT_CLOCK_START_COUNT', fn=_pad_clocks),
        Rule(name='253-1 stop', column='SPACECRAFT_CLOCK_STOP_COUNT', fn=_pad_clocks),
        *[replace(substitute(f'253-5 {c}', c, {'0': FILL}), keys=no_geometry)
          for c in ANGLE_COLUMNS],
        substitute('253-7', 'TARGET_NAME', TARGETS),
        permute_items('253-12', 'INST_CMPRS_PARAM', [1, 3, 0, 2]),
        sort_members('253-13', 'IMAGE_OBSERVATION_TYPE', joiner=','),
        substitute('253-14', 'MISSION_PHASE_NAME', PHASES),
        substitute('253-16', 'INST_CMPRS_RATIO', {'-999': FILL}),
    ]
    apply_rules(table, rules)

    changes = compare_tables(before, table)
    problems = []
    if changes.outside != 0:
        problems.append(f'{changes.outside} rows changed between fields')
    if changes.added or changes.removed or changes.moved:
        problems.append('rows were added, removed or moved')
    allowed = {'SPACECRAFT_CLOCK_START_COUNT', 'SPACECRAFT_CLOCK_STOP_COUNT',
               *ANGLE_COLUMNS, 'TARGET_NAME', 'INSTRUMENT_MODE_ID', 'INST_CMPRS_PARAM',
               'IMAGE_OBSERVATION_TYPE', 'MISSION_PHASE_NAME', 'INST_CMPRS_RATIO'}
    extra = sorted(set(changes.fields) - allowed)
    if len(extra) > 0:
        problems.append(f'unexpected columns changed: {extra}')
    if len(problems) > 0:
        raise ValueError(f'{volume}: ' + '; '.join(problems))
    return table, changes.fields


#===============================================================================
def _wrapped(label: str, column: str, text: str) -> str:
    """A quoted DESCRIPTION value wrapped in the style of the column's own.

    Continuation lines start one column after the opening quote, as in the label, and
    no line passes column 80.
    """
    block = re.search(r'NAME\s*=\s*' + column + r'\s.*?^(\s*DESCRIPTION\s*=\s*)"', label,
                      flags=re.S | re.M)
    if block is None:
        raise ValueError(f'{column} has no DESCRIPTION')
    indent = len(block.group(1)) + 1
    lines = textwrap.wrap('"' + text + '"', width=80,
                          initial_indent=' ' * indent, subsequent_indent=' ' * indent)
    return '\n'.join([lines[0].lstrip()] + lines[1:])


#===============================================================================
def _pad_clocks(values: list[str]) -> list[str]:
    """Item 1: give a clock count the three tick digits the labels write.

    The tables dropped the trailing zeros, so the digits that remain are the leading
    ones: ``.12`` was ``.120``. ``UNK`` is left as it is.
    """
    result = []
    for value in values:
        match = re.fullmatch(r'(\d+)(?:\.(\d{0,3}))?', value)
        if match is None:
            if value != 'UNK':
                raise ValueError(f'not a clock count: {value!r}')
            result.append(value)
            continue
        result.append(match.group(1) + '.' + (match.group(2) or '').ljust(3, '0'))
    return result


#===============================================================================
def _special_declarations(path: Path) -> dict[str, list[tuple[str, str]]]:
    """The special-value declarations of each column of a label, as written.

    Parameters:
        path: The label.

    Returns:
        For each column NAME, its (keyword, value text) statements among
        SPECIAL_KEYWORDS, in label order, each with the keyword it follows.
    """
    text = path.read_text(encoding='latin-1')
    result: dict[str, list[tuple[str, str]]] = {}
    for block in re.findall(r'OBJECT\s*=\s*COLUMN(.*?)END_OBJECT\s*=\s*COLUMN', text,
                            flags=re.S):
        name = re.search(r'^\s*NAME\s*=\s*(\S+)', block, flags=re.M)
        if name is None:
            raise ValueError(f'{path}: a COLUMN without a NAME')
        statements = re.findall(r'^\s*([A-Z_]+)\s*=\s*(.*?)\s*$', block, flags=re.M)
        result[name.group(1)] = [(k, v) for (k, v) in statements
                                 if k in SPECIAL_KEYWORDS]
    return result


#===============================================================================
def _declaration_edits(table: FixedTable,
                       template: dict[str, list[tuple[str, str]]]) -> list[LabelEdit]:
    """Item 15: the edits that give a bare label the template's declarations.

    Each declaration goes after the column's FORMAT (or DATA_TYPE), in the template's
    order. A column whose declarations differ from the template's in any other way is
    refused.
    """
    if list(table.columns) != list(template):
        raise ValueError('the label does not have the template\'s columns')
    edits = []
    for name, statements in template.items():
        anchor = 'FORMAT' if table.columns[name].fmt is not None else 'DATA_TYPE'
        for keyword, value in statements:
            edits.append(LabelEdit(keyword, 'insert', value=value, column=name,
                                   after=anchor))
            anchor = keyword
    return edits


#===============================================================================
def check_cumulative(metadata: Path, collection: str,
                     corrected: dict[str, FixedTable]) -> None:
    """Check that a cumulative still matches each corrected volume of its collection.

    Every cumulative row that was identical to its volume's row before must be identical
    after.

    Raises:
        ValueError: If a row that matched its volume no longer does.
    """
    cumulative_id = CUMULATIVES[collection]
    before = FixedTable.read(metadata / collection / cumulative_id /
                             f'{cumulative_id}_index.lbl', key_columns=CUMULATIVE_KEY)
    cumulative = corrected[cumulative_id]
    positions = cumulative.key_map()
    checked = 0
    for volume, table in corrected.items():
        if volume in CUMULATIVES.values() or not volume.startswith(collection[:7]):
            continue
        original = FixedTable.read(metadata / collection / volume /
                                   f'{volume}_index.lbl', key_columns=VOLUME_KEY)
        for i, (name,) in enumerate(table.keys()):
            j = positions[(volume, name)]
            if before.rows[j] == original.rows[i]:
                checked += 1
                if cumulative.rows[j] != table.rows[i]:
                    raise ValueError(f'{cumulative_id} no longer matches {volume} '
                                     f'for {name}')
    print(f'{cumulative_id}: {checked} rows still match their volumes')


#===============================================================================
def _check_input(path: Path, pinned: dict[str, str]) -> None:
    """Refuse a table whose checksum differs from the pinned one.

    The permutation of item 12 cannot be recognized once applied, so a table that was
    corrected before, or changed since the checksums were taken, must not be corrected.

    Raises:
        ValueError: If the table's checksum is not the pinned one.
    """
    table = path.with_suffix('.tab')
    digest = hashlib.sha256(table.read_bytes()).hexdigest()
    if pinned.get(table.name) != digest:
        raise ValueError(f'{table} is not the table these corrections were written '
                         f'for; refusing to correct it')


#===============================================================================
def _read_checksums(path: Path) -> dict[str, str]:
    """The pinned checksums, by table file name."""
    result = {}
    for line in path.read_text(encoding='utf-8').splitlines():
        digest, name = line.split()
        result[name] = digest
    return result


#===============================================================================
def _check_counts(cumulative: str, changes: Counter[str], totals: Counter[str],
                  expected: dict[str, int]) -> None:
    """Check a cumulative's counts against its volumes' and the expected ones.

    Raises:
        ValueError: If a count differs.
    """
    if changes != totals:
        raise ValueError(f'{cumulative} changes {dict(changes)}; its volumes '
                         f'{dict(totals)}')
    if dict(changes) != expected:
        raise ValueError(f'{cumulative} changes {dict(changes)}; expected {expected}')
    print(f'{cumulative}: counts match the volumes and the expected numbers')


#===============================================================================
def _report(volume: str, changes: Counter[str]) -> None:
    """Print the number of rows changed in each column of one table."""
    text = ', '.join(f'{c} {n}' for c, n in sorted(changes.items())) or 'no changes'
    print(f'{volume}: {text}', file=sys.stdout)


if __name__ == '__main__':
    main()
