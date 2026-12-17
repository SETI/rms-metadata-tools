################################################################################
# tests/index_correct/test_table.py: a fixed-width table and its label as text.
################################################################################
"""Tests for FixedTable and format_item."""
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from metadata_tools.index_support.correct import (
    Column,
    FixedTable,
    LabelEdit,
    format_item,
    insert_rows,
)

from .conftest import LABEL, ROW_BYTES, ROWS

MakeTable = Callable[..., FixedTable]


#===============================================================================
def _write_pair(directory: Path) -> Path:
    """Write the test label and table into `directory` and return the label path."""
    label_path = directory / 'T_index.lbl'
    label_path.write_bytes(LABEL.encode('latin-1'))
    (directory / 'T_index.tab').write_bytes(''.join(ROWS).encode('latin-1'))
    return label_path


#===============================================================================
# layout and fields
#===============================================================================
def test_layout_from_label(make_table: MakeTable) -> None:
    """Columns, ROW_BYTES and the table name come from the label."""
    table = make_table()
    assert table.row_bytes == ROW_BYTES
    assert table.table_name == 'T_index.tab'
    assert list(table.columns) == ['FILE_NAME', 'VALUE', 'PAIR']
    assert table.columns['PAIR'] == Column(name='PAIR', start=18, width=7, items=2,
                                           item_bytes=3, item_offset=4,
                                           data_type='ASCII_INTEGER', fmt='I3')
    assert table.columns['VALUE'].fmt == 'F6.2'
    assert table.columns['PAIR'].spans() == [(18, 21), (22, 25)]


def test_fields_and_keys(make_table: MakeTable) -> None:
    """Fields read stripped or raw; keys come from the key columns."""
    table = make_table()
    assert table.field(0, 'PAIR') == ['1', '2']
    assert table.field(0, 'FILE_NAME', raw=True) == ['A1.LBL  ']
    assert table.keys() == [('A1.LBL',), ('B2.LBL',), ('C3.LBL',)]
    assert table.key_map() == {('A1.LBL',): 0, ('B2.LBL',): 1, ('C3.LBL',): 2}


def test_set_field_writes_each_item_in_place(make_table: MakeTable) -> None:
    """Only the field's bytes change, each item at its width."""
    table = make_table()
    table.set_field(1, 'PAIR', ['10', 200])
    table.set_field(1, 'FILE_NAME', ['Z.LBL'])
    assert table.rows[1] == '"Z.LBL   ",  0.00, 10,200\r\n'


def test_set_field_refusals(make_table: MakeTable) -> None:
    """The item count must match and every value must fit."""
    table = make_table()
    with pytest.raises(ValueError, match='has 2 items; got 1'):
        table.set_field(0, 'PAIR', ['1'])
    with pytest.raises(ValueError, match='does not fit'):
        table.set_field(0, 'FILE_NAME', ['TOO_LONG.LBL'])
    assert table.rows[0] == ROWS[0]


#===============================================================================
# format_item
#===============================================================================
@pytest.mark.parametrize(('column', 'value', 'expected'), [
    ('FILE_NAME', ' X ', 'X       '),
    ('VALUE', '1.5', '   1.5'),
    ('VALUE', 1.5, '  1.50'),
    ('PAIR', 7, '  7'),
])
def test_format_item(make_table: MakeTable, column: str, value: Any,
                     expected: str) -> None:
    """Text is justified by type; numbers are written with the FORMAT."""
    assert format_item(make_table().columns[column], value) == expected


def test_format_item_without_format_uses_str() -> None:
    """A number in a column without FORMAT is written as str(), right-justified."""
    column = Column(name='N', start=0, width=4, items=1, item_bytes=4, item_offset=4,
                    data_type='ASCII_INTEGER', fmt=None)
    assert format_item(column, 12) == '  12'


@pytest.mark.parametrize(('column', 'value'), [('VALUE', 12345.0), ('PAIR', '1234')])
def test_format_item_overflow_raises(make_table: MakeTable, column: str,
                                     value: Any) -> None:
    """A value too wide, or one the FORMAT can only write as asterisks, raises."""
    with pytest.raises(ValueError, match='does not fit'):
        format_item(make_table().columns[column], value)


#===============================================================================
# construction refusals
#===============================================================================
def test_rows_must_fill_whole_records(make_table: MakeTable) -> None:
    """The table text must be a whole number of rows."""
    with pytest.raises(ValueError, match='not a multiple of ROW_BYTES 27'):
        make_table(rows=[ROWS[0], 'x'])


def test_row_count_must_match_label(make_table: MakeTable) -> None:
    """The row count must equal the label's ROWS."""
    with pytest.raises(ValueError, match='table has 2 rows; label gives 3'):
        make_table(rows=ROWS[:2])


def test_keys_must_be_unique(make_table: MakeTable) -> None:
    """Two rows with the same key are refused."""
    with pytest.raises(ValueError, match='two rows have the key'):
        make_table(rows=[ROWS[0], ROWS[0], ROWS[2]])


def test_key_columns_must_exist() -> None:
    """A key column must be in the label."""
    with pytest.raises(ValueError, match='key columns not in the label'):
        FixedTable(LABEL, ''.join(ROWS), key_columns=('NOPE',))


def test_columns_must_lie_inside_the_row(make_table: MakeTable) -> None:
    """A column reaching past ROW_BYTES is refused."""
    label = LABEL.replace('START_BYTE                  = 19',
                          'START_BYTE                  = 22')
    with pytest.raises(ValueError, match='PAIR lies outside the row'):
        make_table(label=label)


def test_label_needs_one_table_pointer() -> None:
    """The label's table object must have a pointer to a separate file."""
    label = LABEL.replace('^INDEX_TABLE ', '^OTHER_TABLE ')
    with pytest.raises(ValueError, match='does not name a separate table file'):
        FixedTable(label, ''.join(ROWS), key_columns=('FILE_NAME',))


def test_label_needs_one_table_object() -> None:
    """A label with no table object with columns is refused."""
    with pytest.raises(ValueError, match='0 table objects'):
        FixedTable('PDS_VERSION_ID = PDS3\r\nEND\r\n', '', key_columns=())


#===============================================================================
# label edits
#===============================================================================
def test_edit_label_rereads_layout(make_table: MakeTable) -> None:
    """A renamed column is found under its new name after the edit."""
    table = make_table()
    table.edit_label([LabelEdit('NAME', 'set', value='COUNTS', column='PAIR')])
    assert list(table.columns) == ['FILE_NAME', 'VALUE', 'COUNTS']
    assert table.field(0, 'COUNTS') == ['1', '2']


def test_edit_label_must_keep_row_bytes(make_table: MakeTable) -> None:
    """An edit that changes ROW_BYTES is refused."""
    table = make_table()
    with pytest.raises(ValueError, match='change ROW_BYTES from 27 to 28'):
        table.edit_label([LabelEdit('ROW_BYTES', 'set', value='28', in_table=True)])


#===============================================================================
# read and write
#===============================================================================
def test_read_write_round_trip_is_identical(tmp_path: Path) -> None:
    """Reading and writing changes no byte of the label or the table."""
    source = tmp_path / 'in'
    source.mkdir()
    table = FixedTable.read(_write_pair(source), key_columns=('FILE_NAME',))
    out = tmp_path / 'out'
    out.mkdir()
    table.write(out / 'T_index.lbl')
    assert (out / 'T_index.lbl').read_bytes() == (source / 'T_index.lbl').read_bytes()
    assert (out / 'T_index.tab').read_bytes() == (source / 'T_index.tab').read_bytes()


def test_write_refuses_its_input(tmp_path: Path) -> None:
    """A table is never written over the files it was read from."""
    label_path = _write_pair(tmp_path)
    table = FixedTable.read(label_path, key_columns=('FILE_NAME',))
    with pytest.raises(ValueError, match='refusing to write over the input'):
        table.write(label_path)


def test_write_updates_row_counts(make_table: MakeTable, tmp_path: Path) -> None:
    """After rows are added, ROWS and FILE_RECORDS give the new count."""
    table = make_table()
    insert_rows(table, ['"D4.LBL  ",  1.00,  7,  8\r\n'])
    table.write(tmp_path / 'T_index.lbl')
    label = (tmp_path / 'T_index.lbl').read_bytes().decode('latin-1')
    assert 'FILE_RECORDS                    = 4\r\n' in label
    assert '  ROWS                          = 4\r\n' in label
    assert len((tmp_path / 'T_index.tab').read_bytes()) == 4 * ROW_BYTES


def test_write_updates_rows_without_file_records(make_table: MakeTable,
                                                 tmp_path: Path) -> None:
    """A label without FILE_RECORDS gets only its ROWS updated."""
    label = LABEL.replace('FILE_RECORDS                    = 3\r\n', '')
    table = make_table(label=label)
    insert_rows(table, ['"D4.LBL  ",  1.00,  7,  8\r\n'])
    table.write(tmp_path / 'T_index.lbl')
    text = (tmp_path / 'T_index.lbl').read_bytes().decode('latin-1')
    assert 'FILE_RECORDS' not in text
    assert '  ROWS                          = 4\r\n' in text


#===============================================================================
# layout checks
#===============================================================================
@pytest.mark.parametrize(('old', 'new', 'message'), [
    ('START_BYTE                  = 2', 'START_BYTE                  = 0',
     'FILE_NAME starts before the row'),
    ('START_BYTE                  = 12', 'START_BYTE                  = 9',
     'columns FILE_NAME and VALUE share bytes'),
    ('ITEM_OFFSET                 = 4', 'ITEM_OFFSET                 = 5',
     'an item of column PAIR lies outside its field'),
    ('ITEM_OFFSET                 = 4', 'ITEM_OFFSET                 = 2',
     'columns PAIR and PAIR share bytes'),
    ('^INDEX_TABLE                    = "T_index.tab"',
     '^INDEX_TABLE                    = ("T_index.tab", 2)', 'gives an offset'),
])
def test_layout_refusals(make_table: MakeTable, old: str, new: str, message: str) -> None:
    """A column before the row or outside its field, a shared byte, or an offset."""
    assert LABEL.count(old) == 1
    with pytest.raises(ValueError, match=message):
        make_table(label=LABEL.replace(old, new))


def test_edit_label_refused_leaves_table_unchanged(make_table: MakeTable) -> None:
    """A refused edit leaves the label and the layout as they were."""
    table = make_table()
    with pytest.raises(ValueError, match='change ROW_BYTES'):
        table.edit_label([LabelEdit('NAME', 'set', value='COUNTS', column='PAIR'),
                          LabelEdit('ROW_BYTES', 'set', value='28', in_table=True)])
    assert table.label == LABEL
    assert table.row_bytes == ROW_BYTES
    assert list(table.columns) == ['FILE_NAME', 'VALUE', 'PAIR']


#===============================================================================
# fields
#===============================================================================
def test_set_items_keeps_the_bytes_of_other_items(make_table: MakeTable) -> None:
    """Writing one item leaves the padding of the other exactly as it was."""
    table = make_table(rows=['"A1.LBL  ", 12.50, 1 ,  2\r\n', *ROWS[1:]])
    table.set_items(0, 'PAIR', {1: 9})
    assert table.rows[0] == '"A1.LBL  ", 12.50, 1 ,  9\r\n'


def test_set_field_that_fails_leaves_the_row(make_table: MakeTable) -> None:
    """If the second item does not fit, the first is not written either."""
    table = make_table()
    with pytest.raises(ValueError, match='does not fit PAIR'):
        table.set_field(0, 'PAIR', [7, 1234])
    with pytest.raises(ValueError, match='PAIR has no item 2'):
        table.set_items(0, 'PAIR', {0: 7, 2: 1})
    assert table.rows == list(ROWS)


def test_key_map_refuses_a_repeated_key(make_table: MakeTable) -> None:
    """A key made equal to another by an edit is refused, not silently dropped."""
    table = make_table()
    table.set_field(0, 'FILE_NAME', ['B2.LBL'])
    with pytest.raises(ValueError, match=r"two rows have the key \('B2.LBL',\)"):
        table.key_map()


def test_format_item_refuses_unencodable_text(make_table: MakeTable) -> None:
    """A character with no one-byte encoding is refused when formatted."""
    with pytest.raises(ValueError, match='cannot be written'):
        format_item(make_table().columns['FILE_NAME'], 'A' + chr(0x3b1))


#===============================================================================
# write guards
#===============================================================================
def test_write_refuses_the_input_table(tmp_path: Path) -> None:
    """A new label beside the input would replace the input table: refused."""
    label_path = _write_pair(tmp_path)
    table = FixedTable.read(label_path, key_columns=('FILE_NAME',))
    with pytest.raises(ValueError, match=r'refusing to write over the input .*T_index\.tab'):
        table.write(tmp_path / 'corrected.lbl')
    assert (tmp_path / 'T_index.tab').read_bytes() == ''.join(ROWS).encode('latin-1')


def test_write_refuses_the_input_by_another_path(tmp_path: Path) -> None:
    """A link to the input directory does not get around the check."""
    source = tmp_path / 'in'
    source.mkdir()
    table = FixedTable.read(_write_pair(source), key_columns=('FILE_NAME',))
    (tmp_path / 'link').symlink_to(source)
    with pytest.raises(ValueError, match='refusing to write over the input'):
        table.write(tmp_path / 'link' / 'T_index.lbl')


def test_write_refuses_label_and_table_in_one_file(make_table: MakeTable,
                                                   tmp_path: Path) -> None:
    """A label path equal to the table's own name would be overwritten by the table."""
    with pytest.raises(ValueError, match='the label and the table would both be'):
        make_table().write(tmp_path / 'T_index.tab')
    assert list(tmp_path.iterdir()) == []


def test_write_encodes_both_before_writing_either(make_table: MakeTable,
                                                  tmp_path: Path) -> None:
    """Text that cannot be encoded stops the write before any file appears."""
    table = make_table()
    table.rows[0] = table.rows[0].replace('A1', 'A' + chr(0x3b1))
    with pytest.raises(ValueError, match='the table has a character'):
        table.write(tmp_path / 'T_index.lbl')
    assert list(tmp_path.iterdir()) == []
