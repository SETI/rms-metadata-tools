################################################################################
# tests/index_correct/conftest.py: a small fixed-width table and its label.
################################################################################
"""A small fixed-width index table and its label, shared by the correction tests.

Each row is 27 bytes::

    "A1.LBL  ", 12.50,  1,  2<CR><LF>

FILE_NAME is a character column inside quotes (bytes 2-9), VALUE a real (12-17), and
PAIR an integer column of two items, 3 bytes each, 4 apart (19-21 and 23-25).
"""
from collections.abc import Callable, Sequence

import pytest

from metadata_tools.index_support.correct import FixedTable

ROW_BYTES = 27

LABEL = '\r\n'.join([
    'PDS_VERSION_ID                  = PDS3',
    'RECORD_TYPE                     = FIXED_LENGTH',
    'RECORD_BYTES                    = 27',
    'FILE_RECORDS                    = 3',
    '^INDEX_TABLE                    = "T_index.tab"',
    '',
    'INSTRUMENT_NAME                 = "IMAGER"',
    'INSTRUMENT_ID                   = "IMG"',
    '',
    'OBJECT                          = INDEX_TABLE',
    '  INTERCHANGE_FORMAT            = ASCII',
    '  ROWS                          = 3',
    '  ROW_BYTES                     = 27',
    '  COLUMNS                       = 3',
    '  DESCRIPTION                   = "A table (for tests) whose',
    'description runs over two lines."',
    '',
    '  OBJECT                        = COLUMN',
    '    NAME                        = FILE_NAME',
    '    DATA_TYPE                   = CHARACTER',
    '    START_BYTE                  = 2',
    '    BYTES                       = 8',
    '    FORMAT                      = A8',
    '    DESCRIPTION                 = "The file name."',
    '  END_OBJECT                    = COLUMN',
    '',
    '  OBJECT                        = COLUMN',
    '    NAME                        = VALUE',
    '    DATA_TYPE                   = ASCII_REAL',
    '    START_BYTE                  = 12',
    '    BYTES                       = 6',
    '    FORMAT                      = "F6.2"',
    '    NULL_CONSTANT               = -99.00',
    '    DESCRIPTION                 = "A value."',
    '  END_OBJECT                    = COLUMN',
    '',
    '  OBJECT                        = COLUMN',
    '    NAME                        = PAIR',
    '    DATA_TYPE                   = ASCII_INTEGER',
    '    START_BYTE                  = 19',
    '    BYTES                       = 7',
    '    ITEMS                       = 2',
    '    ITEM_BYTES                  = 3',
    '    ITEM_OFFSET                 = 4',
    '    FORMAT                      = I3',
    '    DESCRIPTION                 = "Two counts."',
    '  END_OBJECT                    = COLUMN',
    '',
    'END_OBJECT                      = INDEX_TABLE',
    '',
    'END',
    '',
])

ROWS = (
    '"A1.LBL  ", 12.50,  1,  2\r\n',
    '"B2.LBL  ",  0.00,  3,  4\r\n',
    '"C3.LBL  ",-99.00,  5,  6\r\n',
)


#===============================================================================
@pytest.fixture
def make_table() -> Callable[..., FixedTable]:
    """A factory for the test table, optionally with other rows or another label."""
    def make(rows: Sequence[str] | None = None, label: str = LABEL) -> FixedTable:
        return FixedTable(label, ''.join(ROWS if rows is None else rows),
                          key_columns=('FILE_NAME',))
    return make
