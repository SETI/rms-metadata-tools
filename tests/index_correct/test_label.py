################################################################################
# tests/index_correct/test_label.py: editing one keyword of a PDS3 label.
################################################################################
"""Tests for editing one keyword of a PDS3 label in place."""
import pytest
from pdsparser import PdsLabel

from metadata_tools.index_support.correct import LabelEdit, edit_label, edit_label_all

from .conftest import LABEL


#===============================================================================
def _replaced(label: str, old: str, new: str) -> str:
    """The label with its one line `old` replaced by `new`, terminators included."""
    assert label.count(old + '\r\n') == 1
    return label.replace(old + '\r\n', new + '\r\n')


#===============================================================================
# set
#===============================================================================
def test_set_top_level_value() -> None:
    """A top-level value is replaced and only its line changes."""
    result = edit_label(LABEL, LabelEdit('INSTRUMENT_NAME', 'set', value='"CAMERA"'))
    assert result == _replaced(LABEL,
                             'INSTRUMENT_NAME                 = "IMAGER"',
                             'INSTRUMENT_NAME                 = "CAMERA"')


def test_set_column_value() -> None:
    """A value in one COLUMN object is replaced; the same keyword elsewhere is not."""
    result = edit_label(LABEL, LabelEdit('NULL_CONSTANT', 'set', value='-1.E32',
                                         column='VALUE'))
    assert result == _replaced(LABEL,
                             '    NULL_CONSTANT               = -99.00',
                             '    NULL_CONSTANT               = -1.E32')


def test_set_replaces_every_line_of_a_multiline_value() -> None:
    """A value over two lines is replaced whole, by a value over one or more lines."""
    result = edit_label(LABEL, LabelEdit('DESCRIPTION', 'set', value='"One line.\nTwo."',
                                         in_table=True))
    assert '  DESCRIPTION                   = "One line.\r\nTwo."\r\n' in result
    assert 'runs over two lines' not in result


def test_set_keeps_lf_terminators() -> None:
    """A label with LF line ends keeps them."""
    label = LABEL.replace('\r\n', '\n')
    result = edit_label(label, LabelEdit('INSTRUMENT_ID', 'set', value='"CAM"'))
    assert '\r' not in result
    assert 'INSTRUMENT_ID                   = "CAM"\n' in result


#===============================================================================
# insert
#===============================================================================
def test_insert_top_level_goes_before_the_table_object() -> None:
    """A top-level insert follows the last top-level statement before the table."""
    result = edit_label(LABEL, LabelEdit('INSTRUMENT_HOST_ID', 'insert', value='"SC"'))
    assert 'INSTRUMENT_ID                   = "IMG"\r\n' \
           'INSTRUMENT_HOST_ID              = "SC"\r\n' in result


def test_insert_after_a_named_keyword() -> None:
    """An insert with `after` follows that keyword's statement."""
    result = edit_label(LABEL, LabelEdit('INSTRUMENT_HOST_ID', 'insert', value='"SC"',
                                         after='INSTRUMENT_NAME'))
    assert 'INSTRUMENT_NAME                 = "IMAGER"\r\n' \
           'INSTRUMENT_HOST_ID              = "SC"\r\n' in result


def test_insert_in_table_goes_before_its_columns() -> None:
    """An insert in the table object follows its own keywords, ahead of its columns."""
    result = edit_label(LABEL, LabelEdit('INDEX_TYPE', 'insert', value='SINGLE',
                                         in_table=True))
    assert 'description runs over two lines."\r\n' \
           '  INDEX_TYPE                    = SINGLE\r\n' in result


def test_insert_in_column_goes_last() -> None:
    """An insert in a column follows its last statement, before END_OBJECT."""
    result = edit_label(LABEL, LabelEdit('UNIT', 'insert', value='"s"', column='VALUE'))
    assert '    DESCRIPTION                 = "A value."\r\n' \
           '    UNIT                        = "s"\r\n' \
           '  END_OBJECT                    = COLUMN\r\n' in result


def test_insert_long_keyword_gets_one_space() -> None:
    """A keyword longer than the alignment column is followed by one space."""
    keyword = 'A_VERY_LONG_KEYWORD_NAME_INDEED_X'
    result = edit_label(LABEL, LabelEdit(keyword, 'insert', value='1'))
    assert f'{keyword} = 1\r\n' in result


#===============================================================================
# rename and remove
#===============================================================================
def test_rename_keeps_value_and_alignment() -> None:
    """A rename changes the keyword only, with its ``=`` in the same column."""
    result = edit_label(LABEL, LabelEdit('NULL_CONSTANT', 'rename', column='VALUE',
                                         new_keyword='MISSING_CONSTANT'))
    assert result == _replaced(LABEL,
                             '    NULL_CONSTANT               = -99.00',
                             '    MISSING_CONSTANT            = -99.00')


def test_remove_deletes_every_line_of_the_statement() -> None:
    """A remove deletes a statement whose value runs over several lines."""
    result = edit_label(LABEL, LabelEdit('DESCRIPTION', 'remove', in_table=True))
    assert 'A table (for tests)' not in result
    assert 'description runs over two lines' not in result
    assert '    DESCRIPTION                 = "The file name."' in result


def test_edit_label_all_applies_in_order() -> None:
    """Later edits see earlier ones."""
    result = edit_label_all(LABEL, [
        LabelEdit('UNIT', 'insert', value='"s"', column='VALUE'),
        LabelEdit('UNIT', 'set', value='"ms"', column='VALUE')])
    assert '    UNIT                        = "ms"\r\n' in result


#===============================================================================
# refusals
#===============================================================================
@pytest.mark.parametrize(('edit', 'message'), [
    (LabelEdit('OBJECT', 'set', value='X'), 'structural'),
    (LabelEdit('UNIT', 'set', value='"s"', column='VALUE'), 'occurs 0 times'),
    (LabelEdit('DESCRIPTION', 'remove'), 'occurs 0 times in the top level'),
    (LabelEdit('NAME', 'insert', value='X', column='VALUE'), 'already in COLUMN VALUE'),
    (LabelEdit('UNIT', 'insert', column='VALUE'), 'needs a value'),
    (LabelEdit('FORMAT', 'set', column='VALUE'), 'needs a value'),
    (LabelEdit('FORMAT', 'rename', column='VALUE'), 'needs a new_keyword'),
    (LabelEdit('FORMAT', 'rename', column='VALUE', new_keyword='BYTES'),
     'BYTES is already in'),
    (LabelEdit('FORMAT', 'set', value='A1', column='NOPE'), '0 COLUMN objects'),
    (LabelEdit('UNIT', 'insert', value='"s"', column='VALUE', after='UNIT'),
     'UNIT occurs 0 times'),
    (LabelEdit('INSTRUMENT_ID', 'set', value='"open'), 'is not complete'),
    (LabelEdit('INSTRUMENT_ID', 'set', value='"CAM"\nINSTRUMENT_HOST_ID = "SC"'),
     'is not a single value'),
    (LabelEdit('UNIT', 'insert', value='1\nX = 2', column='VALUE'),
     'is not a single value'),
])
def test_edit_refusals(edit: LabelEdit, message: str) -> None:
    """Each edit that cannot be made exactly as named raises ValueError."""
    with pytest.raises(ValueError, match=message):
        edit_label(LABEL, edit)


def test_in_table_needs_one_table() -> None:
    """The table scope needs exactly one table object with columns."""
    with pytest.raises(ValueError, match='0 table objects'):
        edit_label('PDS_VERSION_ID = PDS3\r\nX = 1\r\nEND\r\n',
                   LabelEdit('ROWS', 'set', value='1', in_table=True))


def test_insert_into_empty_scope_raises() -> None:
    """An insert needs a statement in its scope to follow."""
    label = 'OBJECT = T\r\nEND_OBJECT = T\r\nEND\r\n'
    with pytest.raises(ValueError, match='no statement to insert after'):
        edit_label(label, LabelEdit('X', 'insert', value='1'))


@pytest.mark.parametrize(('label', 'message'), [
    ('PDS_VERSION_ID = PDS3\r\nX = "open\r\n', 'not closed'),
    ('PDS_VERSION_ID = PDS3\r\nEND_OBJECT = T\r\nEND\r\n', 'unmatched END_OBJECT'),
    ('PDS_VERSION_ID = PDS3\r\nOBJECT = T\r\nX = 1\r\nEND\r\n', 'is not closed'),
])
def test_malformed_labels_raise(label: str, message: str) -> None:
    """A label whose values or objects do not close cannot be edited."""
    with pytest.raises(ValueError, match=message):
        edit_label(label, LabelEdit('PDS_VERSION_ID', 'set', value='PDS3'))


def test_values_with_brackets_comments_and_quotes_are_read_whole() -> None:
    """A value is read to its end across lines, past quotes and comments inside it."""
    label = '\r\n'.join(['PDS_VERSION_ID = PDS3',
                         "LIST = (1, 'a)b', /* note ) */",
                         '        2)',
                         'X = 1',
                         'END', ''])
    result = edit_label(label, LabelEdit('LIST', 'remove'))
    assert result == 'PDS_VERSION_ID = PDS3\r\nX = 1\r\nEND\r\n'


#===============================================================================
# scanning
#===============================================================================
def test_unclosed_comment_ends_at_the_line_break() -> None:
    """A trailing comment without ``*/`` does not swallow the statements after it."""
    label = LABEL.replace('= "IMAGER"', '= "IMAGER" /* the camera')
    result = edit_label(label, LabelEdit('INSTRUMENT_ID', 'set', value='"CAM"'))
    assert result == _replaced(label,
                               'INSTRUMENT_ID                   = "IMG"',
                               'INSTRUMENT_ID                   = "CAM"')


def test_comment_mark_inside_quotes_is_not_a_comment() -> None:
    """``/*`` inside a quoted value does not start a comment."""
    label = LABEL.replace('= "IMAGER"', '= "IMAGER /* not a comment"')
    result = edit_label(label, LabelEdit('INSTRUMENT_ID', 'set', value='"CAM"'))
    assert 'INSTRUMENT_NAME                 = "IMAGER /* not a comment"\r\n' in result
    assert 'INSTRUMENT_ID                   = "CAM"\r\n' in result


def test_quoted_column_name_is_matched_by_its_value() -> None:
    """A COLUMN whose NAME is quoted is found by the name without quotes."""
    label = LABEL.replace('NAME                        = VALUE',
                          'NAME                        = "VALUE"')
    result = edit_label(label, LabelEdit('NULL_CONSTANT', 'set', value='-1.E32',
                                         column='VALUE'))
    assert result == _replaced(label,
                               '    NULL_CONSTANT               = -99.00',
                               '    NULL_CONSTANT               = -1.E32')


def test_crlf_in_a_value_is_not_doubled() -> None:
    """A multiline value given with CRLF gets the label's CRLF once per line."""
    result = edit_label(LABEL, LabelEdit('DESCRIPTION', 'set', value='"One.\r\nTwo."',
                                         in_table=True))
    assert '  DESCRIPTION                   = "One.\r\nTwo."\r\n' in result
    assert '\r\r' not in result


#===============================================================================
# edit_label_all parses once
#===============================================================================
def test_edit_label_all_parses_the_label_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """A batch of edits is parsed once, after the last edit, not after each."""
    parses: list[int] = []
    real = PdsLabel.from_string

    def counting(text: str) -> object:
        parses.append(1)
        return real(text)

    monkeypatch.setattr(PdsLabel, 'from_string', staticmethod(counting))
    edit_label_all(LABEL, [LabelEdit('INSTRUMENT_NAME', 'set', value='"CAMERA"'),
                           LabelEdit('UNIT', 'insert', value='"s"', column='VALUE'),
                           LabelEdit('NULL_CONSTANT', 'remove', column='VALUE')])
    assert len(parses) == 1


def test_edit_label_all_names_the_edit_that_breaks_the_label() -> None:
    """When the batch does not parse, the error names the first edit that broke it."""
    with pytest.raises(ValueError,
                       match='does not parse after editing INSTRUMENT_ID in the top level'):
        edit_label_all(LABEL, [LabelEdit('INSTRUMENT_NAME', 'set', value='"CAMERA"'),
                               LabelEdit('INSTRUMENT_ID', 'set', value=''),
                               LabelEdit('UNIT', 'insert', value='"s"', column='VALUE')])


def test_edit_label_all_names_the_breaking_edit_before_a_failing_one() -> None:
    """An edit that breaks the label is named even when a later edit's checks fail."""
    with pytest.raises(ValueError,
                       match='does not parse after editing INSTRUMENT_ID in the top level'):
        edit_label_all(LABEL, [LabelEdit('INSTRUMENT_ID', 'set', value=''),
                               LabelEdit('UNIT', 'set', value='"s"', column='VALUE')])


def test_edit_label_all_reports_a_failing_edit_after_good_ones() -> None:
    """With no earlier edit breaking the label, the failing edit's own error is raised."""
    with pytest.raises(ValueError, match='UNIT occurs 0 times'):
        edit_label_all(LABEL, [LabelEdit('INSTRUMENT_NAME', 'set', value='"CAMERA"'),
                               LabelEdit('UNIT', 'set', value='"s"', column='VALUE')])


@pytest.mark.parametrize('in_table', [False, True])
def test_column_opener_with_a_trailing_comment_is_a_column(in_table: bool) -> None:
    """``OBJECT = COLUMN /* ... */`` opens a column, for column and table edits alike."""
    label = LABEL.replace('  OBJECT                        = COLUMN',
                          '  OBJECT                        = COLUMN /* a column */')
    assert label != LABEL
    if in_table:
        edit = LabelEdit('ROWS', 'set', value='4', in_table=True)
        expected = label.replace('  ROWS                          = 3\r\n',
                                 '  ROWS                          = 4\r\n')
    else:
        edit = LabelEdit('NULL_CONSTANT', 'set', value='-1', column='VALUE')
        expected = label.replace('    NULL_CONSTANT               = -99.00\r\n',
                                 '    NULL_CONSTANT               = -1\r\n')
    assert expected != label
    assert edit_label(label, edit) == expected
