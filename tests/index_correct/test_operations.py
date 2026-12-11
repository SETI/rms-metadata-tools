################################################################################
# tests/index_correct/test_operations.py: guarded corrections to a table.
################################################################################
"""Tests for the guarded correction operations."""
from collections import Counter
from collections.abc import Callable
from pathlib import Path

import pytest

from metadata_tools.index_support.correct import (
    FixedTable,
    LabelEdit,
    Rule,
    ValueCorrection,
    apply_rules,
    apply_value_corrections,
    compare_tables,
    insert_rows,
    permute_items,
    read_corrections,
    reorder_rows,
    sort_members,
    substitute,
)

from .conftest import ROWS

MakeTable = Callable[..., FixedTable]

A, B, C = ('A1.LBL',), ('B2.LBL',), ('C3.LBL',)
NEW_ROW = '"D4.LBL  ",  1.00,  7,  8\r\n'


#===============================================================================
# reorder_rows
#===============================================================================
def test_reorder_rows(make_table: MakeTable) -> None:
    """Rows take the new order; the count is of rows that moved."""
    table = make_table()
    assert reorder_rows(table, [C, B, A]) == 2
    assert table.rows == [ROWS[2], ROWS[1], ROWS[0]]


@pytest.mark.parametrize(('order', 'message'), [
    ([A, A, B], 'repeats a key'),
    ([A, B], 'differs from the table'),
    ([A, B, ('X',)], 'differs from the table'),
])
def test_reorder_refusals(make_table: MakeTable, order: list[tuple[str, ...]],
                          message: str) -> None:
    """The new order must be the table's keys, each once."""
    table = make_table()
    with pytest.raises(ValueError, match=message):
        reorder_rows(table, order)
    assert table.rows == list(ROWS)


#===============================================================================
# apply_value_corrections
#===============================================================================
def test_value_corrections(make_table: MakeTable) -> None:
    """Each field holding its old value gets the new one; nothing else changes."""
    table = make_table()
    count = apply_value_corrections(table, [
        ValueCorrection(key=B, column='VALUE', old='0.00', new=-99.0, reason='r'),
        ValueCorrection(key=C, column='PAIR', old='6', new='9', reason='r', item=1)])
    assert count == 2
    assert table.rows == [ROWS[0],
                          '"B2.LBL  ",-99.00,  3,  4\r\n',
                          '"C3.LBL  ",-99.00,  5,  9\r\n']


def test_value_corrections_same_field_two_items(make_table: MakeTable) -> None:
    """Two corrections to two items of one field are both made."""
    table = make_table()
    apply_value_corrections(table, [
        ValueCorrection(key=A, column='PAIR', old='1', new='11', reason='r', item=0),
        ValueCorrection(key=A, column='PAIR', old='2', new='22', reason='r', item=1)])
    assert table.field(0, 'PAIR') == ['11', '22']


@pytest.mark.parametrize(('correction', 'message'), [
    (ValueCorrection(key=('X',), column='VALUE', old='0', new='1', reason='r'),
     'no row has the key'),
    (ValueCorrection(key=A, column='NOPE', old='0', new='1', reason='r'), 'no column NOPE'),
    (ValueCorrection(key=A, column='PAIR', old='1', new='2', reason='r'),
     'has 2 items; name one'),
    (ValueCorrection(key=A, column='PAIR', old='1', new='2', reason='r', item=2),
     'has no item 2'),
    (ValueCorrection(key=A, column='VALUE', old='0.00', new='1', reason='r'),
     "is '12.50', not '0.00'"),
    (ValueCorrection(key=A, column='VALUE', old='12.50', new='1234567', reason='r'),
     'does not fit'),
])
def test_value_correction_refusals(make_table: MakeTable, correction: ValueCorrection,
                                   message: str) -> None:
    """A correction that cannot be made as named raises and changes nothing."""
    table = make_table()
    with pytest.raises(ValueError, match=message):
        apply_value_corrections(table, [correction])
    assert table.rows == list(ROWS)


def test_value_corrections_are_all_or_nothing(make_table: MakeTable) -> None:
    """If any correction fails its check, none is written."""
    table = make_table()
    with pytest.raises(ValueError, match='not'):
        apply_value_corrections(table, [
            ValueCorrection(key=A, column='VALUE', old='12.50', new='1', reason='r'),
            ValueCorrection(key=B, column='VALUE', old='5.00', new='1', reason='r')])
    assert table.rows == list(ROWS)


def test_value_corrections_refuse_duplicates(make_table: MakeTable) -> None:
    """Two corrections to one field are refused."""
    table = make_table()
    one = ValueCorrection(key=A, column='VALUE', old='12.50', new='1', reason='r')
    with pytest.raises(ValueError, match='two corrections for VALUE'):
        apply_value_corrections(table, [one, one])


#===============================================================================
# read_corrections
#===============================================================================
def test_read_corrections(tmp_path: Path) -> None:
    """Rows of the CSV become corrections, keyed per volume or by (volume, key)."""
    path = tmp_path / 'corrections.csv'
    path.write_text('volume,key,column,old,new,reason,item\n'
                    'V1,A1.LBL,VALUE,12.50,13.00,"258-1: from label",\n'
                    'V2,B2.LBL,PAIR,4,5,why,1\n', encoding='utf-8')
    plain = read_corrections(path)
    assert plain[0] == ValueCorrection(key=A, column='VALUE', old='12.50', new='13.00',
                                       reason='258-1: from label', item=None, volume='V1')
    assert plain[1].item == 1
    assert [c.key for c in read_corrections(path, cumulative=True)] == \
        [('V1', 'A1.LBL'), ('V2', 'B2.LBL')]


def test_read_corrections_without_item_column(tmp_path: Path) -> None:
    """The item column is optional."""
    path = tmp_path / 'c.csv'
    path.write_text('volume,key,column,old,new,reason\nV1,A1.LBL,VALUE,1,2,r\n',
                    encoding='utf-8')
    assert read_corrections(path)[0].item is None


def test_read_corrections_needs_header(tmp_path: Path) -> None:
    """A CSV without the needed columns is refused."""
    path = tmp_path / 'c.csv'
    path.write_text('volume,key,column\nV1,A1.LBL,VALUE\n', encoding='utf-8')
    with pytest.raises(ValueError, match=r"lacks the columns \['old', 'new', 'reason'\]"):
        read_corrections(path)


#===============================================================================
# rules
#===============================================================================
def test_substitute(make_table: MakeTable) -> None:
    """Matching items are replaced; the count is of rows changed."""
    table = make_table()
    counts = apply_rules(table, [substitute('null', 'VALUE', {'-99.00': '-999'}),
                                 substitute('ones', 'PAIR', {'1': '0', '6': '0'})])
    assert counts == Counter({'null': 1, 'ones': 2})
    assert table.field(2, 'VALUE') == ['-999']
    assert table.field(0, 'PAIR') == ['0', '2']


def test_substitute_refuses_chains() -> None:
    """A substitution whose new value is also an old one is refused."""
    with pytest.raises(ValueError, match='values are also keys'):
        substitute('s', 'VALUE', {'1': '2', '2': '3'})


def test_rule_restricted_to_keys(make_table: MakeTable) -> None:
    """A rule with keys changes only those rows."""
    table = make_table()
    counts = apply_rules(table, [permute_items('swap', 'PAIR', [1, 0], keys=frozenset({B}))])
    assert counts['swap'] == 1
    assert [table.field(i, 'PAIR') for i in range(3)] == [['1', '2'], ['4', '3'], ['5', '6']]


def test_permute_items_is_not_checked_for_idempotence(make_table: MakeTable) -> None:
    """A permutation changes every row once, though a second run would undo it."""
    table = make_table()
    assert apply_rules(table, [permute_items('swap', 'PAIR', [1, 0])])['swap'] == 3


def test_permute_items_needs_a_permutation() -> None:
    """An order that is not a permutation is refused."""
    with pytest.raises(ValueError, match='is not a permutation'):
        permute_items('p', 'PAIR', [0, 0])


def test_sort_members() -> None:
    """Members of a list in one field are stripped, sorted and rejoined."""
    rule = sort_members('sort', 'OBS')
    assert rule.fn(['SCIENCE,CALIBRATION', 'B, A']) == ['CALIBRATION, SCIENCE', 'A, B']


def test_rule_that_changes_its_own_result_is_refused(make_table: MakeTable) -> None:
    """An idempotent rule must leave its own result unchanged."""
    table = make_table()
    grow = Rule(name='grow', column='PAIR', fn=lambda v: [str(int(x) + 1) for x in v])
    with pytest.raises(ValueError, match='grow changes its own result'):
        apply_rules(table, [grow])


@pytest.mark.parametrize(('rule', 'message'), [
    (substitute('s', 'NOPE', {'1': '2'}), 'no column NOPE'),
    (Rule(name='r', column='PAIR', fn=lambda v: v[:1]), 'returned 1 values for 2'),
    (Rule(name='r', column='PAIR', fn=lambda v: v, keys=frozenset({('X',)})),
     'keys not in the table'),
])
def test_rule_refusals(make_table: MakeTable, rule: Rule, message: str) -> None:
    """A rule that names an unknown column or key, or misreturns, raises."""
    with pytest.raises(ValueError, match=message):
        apply_rules(make_table(), [rule])


#===============================================================================
# insert_rows
#===============================================================================
def test_insert_rows_at_end_and_after(make_table: MakeTable) -> None:
    """Rows go at the end, or after the row named."""
    table = make_table()
    assert insert_rows(table, [NEW_ROW]) == 1
    assert table.rows[-1] == NEW_ROW
    table = make_table()
    insert_rows(table, [NEW_ROW], after=A)
    assert table.keys() == [A, ('D4.LBL',), B, C]


@pytest.mark.parametrize(('rows', 'after', 'message'), [
    (['short\r\n'], None, 'is 7 bytes, not 27'),
    ([ROWS[1]], None, 'repeat a key'),
    ([NEW_ROW, NEW_ROW], None, 'repeat a key'),
    ([NEW_ROW], ('X',), 'no row has the key'),
])
def test_insert_refusals(make_table: MakeTable, rows: list[str],
                         after: tuple[str, ...] | None, message: str) -> None:
    """Rows of the wrong length or with a key already present are refused."""
    table = make_table()
    with pytest.raises(ValueError, match=message):
        insert_rows(table, rows, after=after)
    assert table.rows == list(ROWS)


#===============================================================================
# compare_tables
#===============================================================================
def test_compare_tables(make_table: MakeTable) -> None:
    """Changes are counted by column, with rows moved, added and removed."""
    before = make_table()
    after = make_table()
    after.edit_label([LabelEdit('NAME', 'set', value='COUNTS', column='PAIR')])
    reorder_rows(after, [B, A, C])
    apply_value_corrections(after, [
        ValueCorrection(key=A, column='COUNTS', old='1', new='0', reason='r', item=0)])
    after.rows[2] = after.rows[2][:-2] + '\n\n'       # a byte outside every column
    after.rows.append(NEW_ROW)
    del after.rows[1]                                  # removes A1

    changes = compare_tables(before, after)
    assert changes.fields == Counter()
    assert changes.added == [('D4.LBL',)]
    assert changes.removed == [A]
    assert changes.moved == 2                         # B2 and C3, after A1 is removed
    assert changes.outside == 1


def test_compare_tables_counts_fields(make_table: MakeTable) -> None:
    """A changed field is counted under the column's name after."""
    before = make_table()
    after = make_table()
    apply_rules(after, [substitute('s', 'VALUE', {'0.00': '-99.00'})])
    changes = compare_tables(before, after)
    assert changes.fields == Counter({'VALUE': 1})
    assert (changes.moved, changes.outside, changes.added, changes.removed) == (0, 0, [], [])


def test_compare_tables_needs_same_layout(make_table: MakeTable) -> None:
    """Tables whose columns lie in different bytes cannot be compared."""
    other = make_table()
    other.edit_label([LabelEdit('START_BYTE', 'set', value='13', column='VALUE'),
                      LabelEdit('BYTES', 'set', value='5', column='VALUE')])
    with pytest.raises(ValueError, match='differ in their layout'):
        compare_tables(make_table(), other)


#===============================================================================
# all or nothing, and untouched bytes
#===============================================================================
def test_value_corrections_late_overflow_changes_nothing(make_table: MakeTable) -> None:
    """A fitting correction followed by one too wide leaves every row unchanged."""
    table = make_table()
    with pytest.raises(ValueError, match='does not fit VALUE'):
        apply_value_corrections(table, [
            ValueCorrection(key=A, column='VALUE', old='12.50', new='1.00', reason='r'),
            ValueCorrection(key=B, column='VALUE', old='0.00', new='1234567',
                            reason='r')])
    assert table.rows == list(ROWS)


def test_value_correction_keeps_the_other_item(make_table: MakeTable) -> None:
    """Correcting one item of a field leaves the other item's bytes alone."""
    table = make_table(rows=['"A1.LBL  ", 12.50, 1 ,  2\r\n', *ROWS[1:]])
    apply_value_corrections(table, [ValueCorrection(key=A, column='PAIR', old='2',
                                                    new='9', reason='r', item=1)])
    assert table.rows[0] == '"A1.LBL  ", 12.50, 1 ,  9\r\n'


def test_rules_that_fail_change_nothing(make_table: MakeTable) -> None:
    """A rule that fits the first row but not a later one leaves the table as it was."""
    rules = [substitute('names', 'FILE_NAME', {'C3.LBL': 'Z.LBL'}),
             Rule(name='r', column='VALUE', idempotent=False,
                  fn=lambda v: ['99.00'] if v == ['12.50'] else ['1234567'])]
    table = make_table()
    with pytest.raises(ValueError, match='does not fit VALUE'):
        apply_rules(table, rules)
    assert table.rows == list(ROWS)


def test_rule_writes_only_the_items_it_changes(make_table: MakeTable) -> None:
    """A rule that changes one item leaves the other item's bytes alone."""
    table = make_table(rows=['"A1.LBL  ", 12.50, 1 ,  2\r\n', *ROWS[1:]])
    apply_rules(table, [substitute('s', 'PAIR', {'2': '9'})])
    assert table.rows[0] == '"A1.LBL  ", 12.50, 1 ,  9\r\n'


def test_rule_keys_follow_earlier_rules(make_table: MakeTable) -> None:
    """A rule's keys are found after the rules before it, renames included."""
    table = make_table()
    counts = apply_rules(table, [
        substitute('rename', 'FILE_NAME', {'A1.LBL': 'Z.LBL'}),
        Rule(name='zero', column='VALUE', fn=lambda v: ['0.00'],
             keys=frozenset({('Z.LBL',)}))])
    assert counts == Counter({'rename': 1, 'zero': 1})
    assert table.rows[0] == '"Z.LBL   ",  0.00,  1,  2\r\n'


def test_rule_names_must_differ(make_table: MakeTable) -> None:
    """Two rules of one name are refused before either runs."""
    table = make_table()
    with pytest.raises(ValueError, match=r"rule names are repeated: \['fix'\]"):
        apply_rules(table, [substitute('fix', 'PAIR', {'1': '9'}),
                            substitute('fix', 'PAIR', {'3': '9'})])
    assert table.rows == list(ROWS)


def test_permute_items_needs_the_column_item_count(make_table: MakeTable) -> None:
    """A permutation of two items cannot run on a single-valued column."""
    with pytest.raises(ValueError, match='rule p: VALUE has 1 items, the permutation 2'):
        apply_rules(make_table(), [permute_items('p', 'VALUE', [1, 0])])


def test_insert_needs_the_record_terminator(make_table: MakeTable) -> None:
    """A row of the right length without its CRLF is refused."""
    table = make_table()
    with pytest.raises(ValueError, match='record terminator'):
        insert_rows(table, [NEW_ROW.replace('\r\n', '  ')])
    assert table.rows == list(ROWS)


#===============================================================================
# read_corrections, more
#===============================================================================
def test_read_corrections_keeps_line_breaks_in_a_reason(tmp_path: Path) -> None:
    """A quoted reason over two lines keeps its line break."""
    path = tmp_path / 'c.csv'
    path.write_text('volume,key,column,old,new,reason\n'
                    'V1,A1.LBL,VALUE,1,2,"from label\nverified"\n', encoding='utf-8')
    assert read_corrections(path)[0].reason == 'from label\nverified'


def test_read_corrections_refuses_a_short_record(tmp_path: Path) -> None:
    """A record missing its last fields is refused, not read as None."""
    path = tmp_path / 'c.csv'
    path.write_text('volume,key,column,old,new,reason\nV1,A1.LBL,VALUE,1\n',
                    encoding='utf-8')
    with pytest.raises(ValueError, match='line 2 has too few fields'):
        read_corrections(path)
