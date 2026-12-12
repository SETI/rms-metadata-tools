################################################################################
# scripts/corrections/COISS_xxxx.py - Correct the Cassini ISS index tables.
################################################################################
"""Correct the Cassini ISS index tables, COISS_1001 to COISS_2116 and the cumulatives.

Applies the items of SETI/rms-data-projects#253, as settled in the answers on the
issue, to each volume's ``COISS_nnnn_index.tab`` and its label, and the same corrections to the
cumulative ``COISS_1999`` and ``COISS_2999``.

Corrections:

- **Item 1.** Clock counts that lost their trailing zeros get them back: ``.12``
  becomes ``.120`` and a count with no point gets ``.000``, as the labels write them
  (1,016 start and 914 stop counts).
- **Items 2 and 3.** The 427 early cruise images (COISS_1001, to ``N1343357427_1``) with
  the shutter enabled and a nonzero exposure get the start count one exposure before
  the stop count, from the Cassini spacecraft clock kernel, and ``START_TIME`` =
  ``IMAGE_TIME`` less the exposure. Both are pinned in ``COISS_xxxx_early_cruise.csv``,
  which ``COISS_xxxx_early_cruise.py`` writes. The disabled early cruise images are
  item 9's.
- **Items 4 and 14, and question 6.** ``MISSION_PHASE_NAME`` is the phase of the row's
  ``START_TIME`` by the rule of SETI/rms-data-projects#133, which OPUS uses: every row
  of COISS_1999 and 385,945 of COISS_2999. Its DESCRIPTION says so.
- **Item 5.** ``BIAS_STRIP_MEAN`` and ``DARK_STRIP_MEAN`` no longer declare 0, a real
  value, as their ``NULL_CONSTANT``; nor do ``EMISSION_ANGLE`` and ``INCIDENCE_ANGLE``.
  ``COMMAND_FILE_NAME``'s ``NULL_CONTANT`` is spelled ``NULL_CONSTANT``. In rows with no
  target geometry (``PHASE_ANGLE`` -1e32), an ``EMISSION_ANGLE``, ``INCIDENCE_ANGLE``,
  ``CENTER_LATITUDE`` or ``CENTER_LONGITUDE`` of 0 becomes -1e32, the columns' declared
  fill. ``INST_CMPRS_RATE``'s two null constants are left as they are: each table
  declares the one it writes.
- **Item 6.** A ``MINIMUM_RING_RADIUS`` of -0.001 becomes 0 where the frame contains
  the planet's center, which lies in the ring plane, so that the true minimum is 0:
  pinned in ``COISS_xxxx_ring_center.csv``, which ``COISS_xxxx_ring_center.py`` writes.
  The few -0.001 rows without the center in view are left as they are. The
  DESCRIPTIONs of ``MINIMUM_RING_RADIUS`` and ``MAXIMUM_RING_RADIUS`` say what the
  column holds, what -0.001 still goes with, and what 1e+97 goes with.
- **Item 7.** Provisional and misspelled target names become the official ones.
  ``K07S4`` is Anthe, not the Aegaeon the issue gives: all 127 of its images point at
  Anthe.
- **Item 9.** In every frame whose shutter was disabled, both clock counts are the stop
  count, the image number, and ``START_TIME``, ``STOP_TIME`` and ``IMAGE_MID_TIME`` are
  ``IMAGE_TIME``, all marking the start of the exposure window, as the labels define
  them: 688 later cruise frames whose start was one exposure earlier, and the 116
  early cruise frames of item 2.
- **Item 8.** Each label names the mission, the instrument host and the instrument.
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
- **Question 5.** ``W1338920255_1`` (COISS_1001), a dark frame, carries the
  ``IMAGE_TIME`` of the frame before it. Its four times become its clock count's,
  2000-157T18:08:00.484.

Not done here: item 10 (not an index problem), item 11 (the index's ``SUM4`` for
``N1855753770_1`` is right: the image is 256 by 256, although its label and VICAR header
say ``FULL``), and the -0.001 ring radii of the frames without the planet's center in
view (item 6).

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
    read_corrections,
    sort_members,
    substitute,
)

INPUTS = Path(__file__).with_name('COISS_xxxx_inputs.sha256')
TABLE_POINTER = re.compile(r'^\^\w*TABLE\s*=\s*"?([^"\s]+)"?', re.MULTILINE)
EARLY_CRUISE = Path(__file__).with_name('COISS_xxxx_early_cruise.csv')
# Item 6: the -0.001 rows whose frame contains the planet's center, pinned by
# COISS_xxxx_ring_center.py; its rows leave the reason to this script.
RING_CENTER = Path(__file__).with_name('COISS_xxxx_ring_center.csv')
REASON_RING_CENTER = ("253-6: the frame contains the planet's center, which lies in the "
                      'ring plane, so the minimum ring radius is 0')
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

# Item 7
TARGETS = {
    'K07S4': 'ANTHE',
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

# Question 5 on the issue: a dark frame that took the IMAGE_TIME of the frame before it.
# The time is its clock count's, by the offset of the frames on either side.
WRONG_TIME = ('COISS_1001', 'W1338920255_1.IMG', '2000-157T18:05:28.485',
              '2000-157T18:08:00.484')
TIME_COLUMNS = ('IMAGE_TIME', 'START_TIME', 'STOP_TIME', 'IMAGE_MID_TIME')

# Item 9: in a frame whose shutter was disabled, both counts and all four times mark the
# start of the exposure window, the image number and IMAGE_TIME.
DISABLED_COLUMNS = {'SPACECRAFT_CLOCK_START_COUNT': 'SPACECRAFT_CLOCK_STOP_COUNT',
                    'START_TIME': 'IMAGE_TIME',
                    'STOP_TIME': 'IMAGE_TIME',
                    'IMAGE_MID_TIME': 'IMAGE_TIME'}

# Item 13
OBSERVATION_TYPE_DESCRIPTION = (
    'The purposes of this image, for example OPNAV, SCIENCE, CALIBRATION, ENGINEERING '
    'and/or SUPPORT. (Comes from the IMAGE_OBSERVATION_TYPE_* keywords in the IOI file '
    'parameter set description.) The image label gives them as a set; this column '
    "lists the set's members, up to five, in alphabetical order, separated by commas.")

# Items 4 and 14 and question 6: the mission phase of each row's START_TIME, by the
# rule settled in SETI/rms-data-projects#133 and used by OPUS: the first of these
# ranges that contains the date, each from its first day up to, not including, its last.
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
PHASE_DESCRIPTION = (
    'Mission phase of which this image is a part, from the date of its START_TIME. A '
    'one-day encounter or event, such as JUPITER ENCOUNTER or SATURN ORBIT INSERTION, '
    'takes its own day; every other date takes the cruise phase or mission period that '
    'contains it.')

# Item 6: what the two ring radius markers go with, as read from the data; no
# documentation of either has been found.
RING_DESCRIPTIONS = {
    'MAXIMUM_RING_RADIUS': (
        'Maximum ringplane radius in image. A value of 1e+97 is not a radius: it goes '
        'with an image in which part of the field of view never meets the ring plane in '
        "front of the camera, so that the ring plane's horizon is in view and the "
        'footprint has no outer bound.'),
    'MINIMUM_RING_RADIUS': (
        'Minimum ringplane radius in image: the smallest radius at which a line of sight '
        "meets the planet's equatorial plane in front of the camera, whether or not the "
        "planet hides that point. An image that contains the planet's center, which lies "
        'in that plane, gives 0 in volumes COISS_1001 to COISS_2021, though a few rows '
        'there with the center in view give a radius; later volumes give such an image '
        'a positive minimum. A value of -0.001 is not a radius: a few rows of COISS_1001 '
        "to COISS_2021 give it without the planet's center in view."),
}

# The number of rows each column changes in, summed over the volumes of each
# collection; each cumulative must change the same.
EXPECTED: dict[str, dict[str, int]] = {
    'COISS_1xxx': {
        # item 1, 44; items 2 and 9, 427 and 804; one row is in both 1 and 9
        'SPACECRAFT_CLOCK_START_COUNT': 44 + 427 + 804 - 1,
        'SPACECRAFT_CLOCK_STOP_COUNT': 5,
        'START_TIME': 427 + 688 + 1,
        'STOP_TIME': 1,
        'IMAGE_TIME': 1,
        'IMAGE_MID_TIME': 804 + 1,
        'EMISSION_ANGLE': 8464,
        'INCIDENCE_ANGLE': 8464,
        'CENTER_LATITUDE': 8464,
        'CENTER_LONGITUDE': 8464,
        'INST_CMPRS_PARAM': 3394,
        'IMAGE_OBSERVATION_TYPE': 821,
        'MISSION_PHASE_NAME': 35878,
        # item 6: the -0.001 rows whose frame contains Jupiter's or Saturn's center
        'MINIMUM_RING_RADIUS': 22655,
    },
    'COISS_2xxx': {
        'SPACECRAFT_CLOCK_START_COUNT': 972,
        'SPACECRAFT_CLOCK_STOP_COUNT': 909,
        'CENTER_LONGITUDE': 2094,
        'TARGET_NAME': 344 + 127,
        'INST_CMPRS_PARAM': 23085,
        'IMAGE_OBSERVATION_TYPE': 738,
        'MISSION_PHASE_NAME': 385945,
        'INST_CMPRS_RATIO': 128,
        # item 6: the -0.001 rows whose frame contains Saturn's center
        'MINIMUM_RING_RADIUS': 13957,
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
    descriptions = {'IMAGE_OBSERVATION_TYPE': OBSERVATION_TYPE_DESCRIPTION,
                    'MISSION_PHASE_NAME': PHASE_DESCRIPTION, **RING_DESCRIPTIONS}
    table.edit_label(LABEL_EDITS + INSTRUMENT_EDITS + [
        LabelEdit('DESCRIPTION', 'set', column=column,
                  value=_wrapped(table.label, column, text))
        for column, text in descriptions.items()])

    keys = set(table.keys())

    # Items 2 and 3: the early cruise start counts and times, pinned
    apply_value_corrections(table, [c for c in read_corrections(EARLY_CRUISE,
                                                                cumulative=cumulative)
                                    if c.key in keys])

    # Item 6: the zero minimum ring radii, pinned without their reason
    collection = volume[:7]
    apply_value_corrections(table, [
        replace(c, reason=REASON_RING_CENTER)
        for c in read_corrections(RING_CENTER, cumulative=cumulative)
        if (c.volume.startswith(collection) if cumulative else c.volume == volume)])

    # Question 5: W1338920255_1's times
    (time_volume, time_file, old, new) = WRONG_TIME
    key = (time_volume, time_file) if cumulative else (time_file,)
    if key in keys:
        apply_value_corrections(table, [ValueCorrection(
            key=key, column=c, old=old, new=new, volume=time_volume,
            reason="253 Q5: the IMAGE_TIME of the frame before; the clock count's time")
            for c in TIME_COLUMNS])

    # Item 9, then the phases of the corrected start times
    apply_value_corrections(table, _disabled_corrections(table))
    apply_value_corrections(table, _phase_corrections(table))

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
               *ANGLE_COLUMNS, 'TARGET_NAME', 'INST_CMPRS_PARAM',
               'IMAGE_OBSERVATION_TYPE', 'MISSION_PHASE_NAME', 'INST_CMPRS_RATIO',
               'MINIMUM_RING_RADIUS', *TIME_COLUMNS}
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
def _disabled_corrections(table: FixedTable) -> list[ValueCorrection]:
    """Item 9: the corrections that make each shutter-disabled frame follow one rule.

    Its start count becomes its stop count, and its start, stop and mid times its
    IMAGE_TIME, where they differ.
    """
    corrections = []
    for i in range(len(table.rows)):
        if table.field(i, 'SHUTTER_STATE_ID')[0] != 'DISABLED':
            continue
        for column, source in DISABLED_COLUMNS.items():
            old = table.field(i, column)[0]
            new = table.field(i, source)[0]
            if old != new:
                corrections.append(ValueCorrection(
                    key=table.key(i), column=column, old=old, new=new,
                    reason=f'253-9: a disabled frame\'s {column} is its {source}'))
    return corrections


#===============================================================================
def _phase_corrections(table: FixedTable) -> list[ValueCorrection]:
    """Items 4 and 14: the corrections that give each row the phase of its START_TIME.

    Raises:
        ValueError: If a START_TIME is not a time, or falls in no range.
    """
    corrections = []
    for i in range(len(table.rows)):
        start = table.field(i, 'START_TIME')[0]
        if re.fullmatch(r'\d{4}-\d{3}T[\d:.]+Z?', start) is None:
            raise ValueError(f'{table.key(i)}: START_TIME {start!r} is not a time')
        new = _phase(start[:8])
        old = table.field(i, 'MISSION_PHASE_NAME')[0]
        if old != new:
            corrections.append(ValueCorrection(
                key=table.key(i), column='MISSION_PHASE_NAME', old=old, new=new,
                reason='253-4/14: the phase of the START_TIME, by the rule of #133'))
    return corrections


#===============================================================================
def _phase(day: str) -> str:
    """The mission phase of a day, given as YYYY-DDD."""
    for name, first, end in PHASES:
        if first <= day < end:
            return name
    raise ValueError(f'{day} is in no mission phase')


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

    The table checked is the one the label points to, which must be the table pinned
    for this label.

    Raises:
        ValueError: If the label points elsewhere, or the table's checksum is not the
            pinned one.
    """
    match = TABLE_POINTER.search(path.read_text(encoding='latin-1'))
    expected = path.with_suffix('.tab').name
    if match is None or match.group(1) != expected:
        raise ValueError(f'{path} does not point to {expected}; refusing to correct it')
    table = path.with_name(expected)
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
