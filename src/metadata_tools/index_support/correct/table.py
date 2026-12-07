################################################################################
# correct/table.py - A fixed-width PDS3 table and its label, edited as text.
################################################################################
"""A fixed-width PDS3 table and its label, edited as text.

The table is held as its rows of text. Each field is located by the byte positions its
label gives (START_BYTE, BYTES, ITEMS, ITEM_BYTES, ITEM_OFFSET), so a correction changes
only the bytes of the field it names and every row keeps its length.
"""
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import fortranformat as ff
from filecache import FCPath
from pdsparser import PdsLabel

from .label import LabelEdit, edit_label_all

# Tables and labels are ASCII; Latin-1 reads any byte, so nothing is lost on a round trip.
_ENCODING = 'latin-1'


#===============================================================================
@dataclass(frozen=True)
class Column:
    """The layout of one column of a fixed-width table.

    Attributes:
        name: The column NAME.
        start: Offset of the column's first byte in a row, from 0.
        width: The column's BYTES.
        items: The number of items; 1 for a single value.
        item_bytes: The width of each item; equal to `width` for a single value.
        item_offset: The distance from the start of one item to the next.
        data_type: The DATA_TYPE.
        fmt: The FORMAT, or None if the label gives none.
    """

    name: str
    start: int
    width: int
    items: int
    item_bytes: int
    item_offset: int
    data_type: str
    fmt: str | None

    #===========================================================================
    @property
    def is_character(self) -> bool:
        """True for a character column, whose values are left-justified."""
        return 'CHARACTER' in self.data_type or 'TIME' in self.data_type \
            or 'DATE' in self.data_type

    #===========================================================================
    def spans(self) -> list[tuple[int, int]]:
        """The (start, end) byte offsets in a row of each item of this column."""
        return [(self.start + k * self.item_offset,
                 self.start + k * self.item_offset + self.item_bytes)
                for k in range(self.items)]


#===============================================================================
class FixedTable:
    """A fixed-width PDS3 table and its detached label, as text.

    Attributes:
        label: The label text.
        rows: The rows, each with its record terminator.
        columns: The columns by NAME, in label order.
        key_columns: The columns whose values together identify a row.
        row_bytes: The ROW_BYTES of the table.
        label_path: The path the label was read from, or None.
        table_name: The file name the label's table pointer gives.
    """

    #===========================================================================
    def __init__(self, label: str, table: str, *,
                 key_columns: Sequence[str],
                 label_path: FCPath | None = None) -> None:
        """Build a table from the text of its label and of its rows.

        Parameters:
            label: The label text.
            table: The table text: the rows one after another.
            key_columns: The columns whose values together identify a row, e.g.
                ``('FILE_SPECIFICATION_NAME',)``.
            label_path: The path the label was read from, if any.

        Raises:
            ValueError: If the label has no single table object with columns, a key
                column is not in it, a column lies outside the row, the table text is
                not a whole number of rows, its row count differs from the label's
                ROWS, or two rows have the same key.
        """
        self.label = label
        self.label_path = label_path
        self.key_columns = tuple(key_columns)
        self._read_layout()

        if len(table) % self.row_bytes != 0:
            raise ValueError(f'table length {len(table)} is not a multiple of '
                             f'ROW_BYTES {self.row_bytes}')
        self.rows = [table[i:i + self.row_bytes]
                     for i in range(0, len(table), self.row_bytes)]
        if len(self.rows) != self._label_rows:
            raise ValueError(f'table has {len(self.rows)} rows; label gives '
                             f'{self._label_rows}')
        self._check_keys()

    #===========================================================================
    @classmethod
    def read(cls, label_path: str | Path | FCPath, *,
             key_columns: Sequence[str]) -> 'FixedTable':
        """Read a table and its detached label.

        Parameters:
            label_path: The label. The table is the file its pointer names, in the same
                directory.
            key_columns: The columns whose values together identify a row.

        Returns:
            The table.

        Raises:
            ValueError: As for the constructor.
            FileNotFoundError: If the label or the table is missing.
        """
        label_path = FCPath(label_path)
        label = label_path.read_bytes().decode(_ENCODING)
        table_name = _table_pointer(PdsLabel.from_string(label).as_dict())
        table = (label_path.parent / table_name).read_bytes().decode(_ENCODING)
        return cls(label, table, key_columns=key_columns, label_path=label_path)

    #===========================================================================
    def write(self, label_path: str | Path | FCPath) -> None:
        """Write the label and the table, the table under the name its pointer gives.

        If rows were added or removed, the label's ROWS, and its FILE_RECORDS if it has
        one, are set to the new count first.

        Parameters:
            label_path: Where to write the label; the table goes in the same directory.

        Raises:
            ValueError: If `label_path` is the path the table was read from.
        """
        label_path = FCPath(label_path)
        if self.label_path is not None and \
                label_path.as_posix() == self.label_path.as_posix():
            raise ValueError(f'refusing to write over the input {label_path}')

        if len(self.rows) != self._label_rows:
            count = str(len(self.rows))
            edits = [LabelEdit('ROWS', 'set', value=count, in_table=True)]
            if 'FILE_RECORDS' in self._label_dict:
                edits.append(LabelEdit('FILE_RECORDS', 'set', value=count))
            self.edit_label(edits)

        label_path.write_bytes(self.label.encode(_ENCODING))
        (label_path.parent / self.table_name).write_bytes(
            ''.join(self.rows).encode(_ENCODING))

    #===========================================================================
    def edit_label(self, edits: list[LabelEdit]) -> None:
        """Edit the label and read the column layout again from the result.

        Parameters:
            edits: The edits, applied in order.

        Raises:
            ValueError: If an edit fails (see :func:`edit_label`), or the edited label
                changes ROW_BYTES or no longer covers every key column.
        """
        row_bytes = self.row_bytes
        self.label = edit_label_all(self.label, edits)
        self._read_layout()
        if self.row_bytes != row_bytes:
            raise ValueError(f'the edits change ROW_BYTES from {row_bytes} to '
                             f'{self.row_bytes}')

    #===========================================================================
    def key(self, row: int) -> tuple[str, ...]:
        """The key of a row: the stripped values of its key columns.

        Parameters:
            row: The row index, from 0.

        Returns:
            The key.
        """
        return tuple(self.field(row, name)[0] for name in self.key_columns)

    #===========================================================================
    def keys(self) -> list[tuple[str, ...]]:
        """The keys of all rows, in order."""
        return [self.key(i) for i in range(len(self.rows))]

    #===========================================================================
    def key_map(self) -> dict[tuple[str, ...], int]:
        """The index of each row, from 0, by its key."""
        return {key: i for i, key in enumerate(self.keys())}

    #===========================================================================
    def field(self, row: int, name: str, *, raw: bool = False) -> list[str]:
        """The values of one field.

        Parameters:
            row: The row index, from 0.
            name: The column NAME.
            raw: True to keep the padding; False to strip it.

        Returns:
            One value per item of the column.

        Raises:
            KeyError: If the table has no such column.
        """
        text = self.rows[row]
        values = [text[a:b] for (a, b) in self.columns[name].spans()]
        return values if raw else [v.strip() for v in values]

    #===========================================================================
    def set_field(self, row: int, name: str, values: Sequence[Any]) -> None:
        """Write the values of one field, each at its item's width.

        Parameters:
            row: The row index, from 0.
            name: The column NAME.
            values: One value per item; see :func:`format_item`.

        Raises:
            KeyError: If the table has no such column.
            ValueError: If the number of values differs from ITEMS, or a value does not
                fit its item.
        """
        column = self.columns[name]
        if len(values) != column.items:
            raise ValueError(f'{name} has {column.items} items; got {len(values)} values')
        text = self.rows[row]
        for (a, b), value in zip(column.spans(), values, strict=True):
            text = text[:a] + format_item(column, value) + text[b:]
        self.rows[row] = text

    #===========================================================================
    def _read_layout(self) -> None:
        """Read the table pointer, ROWS, ROW_BYTES and columns from the label.

        Raises:
            ValueError: If the label has no single table object with columns, a key
                column is missing, or a column lies outside the row.
        """
        self._label_dict = PdsLabel.from_string(self.label).as_dict()
        self.table_name = _table_pointer(self._label_dict)
        table = _table_object(self._label_dict)
        self.row_bytes = int(table['ROW_BYTES'])
        self._label_rows = int(table['ROWS'])
        self.columns = {c.name: c for c in _columns(table)}

        missing = [k for k in self.key_columns if k not in self.columns]
        if len(missing) > 0:
            raise ValueError(f'key columns not in the label: {missing}')
        for column in self.columns.values():
            if column.spans()[-1][1] > self.row_bytes:
                raise ValueError(f'column {column.name} lies outside the row')

    #===========================================================================
    def _check_keys(self) -> None:
        """Raise ValueError if two rows have the same key."""
        seen: set[tuple[str, ...]] = set()
        for key in self.keys():
            if key in seen:
                raise ValueError(f'two rows have the key {key}')
            seen.add(key)


#===============================================================================
def format_item(column: Column, value: Any) -> str:
    """Format one value at its item's width.

    Parameters:
        column: The column.
        value: A string is written as given, stripped, then left-justified in a
            character column and right-justified otherwise. A number is formatted with
            the column's FORMAT, or as ``str(value)`` right-justified if it has none.

    Returns:
        The value, exactly ITEM_BYTES (or BYTES) wide.

    Raises:
        ValueError: If the value does not fit.
    """
    if isinstance(value, str):
        text = value.strip()
        text = text.ljust(column.item_bytes) if column.is_character \
            else text.rjust(column.item_bytes)
    elif column.fmt is not None and not column.fmt.startswith('A'):
        text = ff.FortranRecordWriter('(' + column.fmt + ')').write([value])
        text = text.rjust(column.item_bytes)
    else:
        text = str(value).rjust(column.item_bytes)

    if len(text) != column.item_bytes or '*' * column.item_bytes == text:
        raise ValueError(f'{value!r} does not fit {column.name}, '
                         f'{column.item_bytes} bytes wide')
    return text


#===============================================================================
def _table_pointer(label_dict: dict[str, Any]) -> str:
    """The file name the label's table pointer gives.

    Raises:
        ValueError: If the label has no single table pointer to a separate file.
    """
    name = _table_name(label_dict)
    pointer = label_dict.get('^' + name)
    if not isinstance(pointer, str):
        raise ValueError(f'^{name} does not name a separate table file')
    return pointer


#===============================================================================
def _table_name(label_dict: dict[str, Any]) -> str:
    """The name of the label's one table object with columns.

    Raises:
        ValueError: If the label has no such object, or more than one.
    """
    names = [k for k, v in label_dict.items()
             if isinstance(v, dict) and 'ROW_BYTES' in v and 'COLUMNS' in v]
    if len(names) != 1:
        raise ValueError(f'the label has {len(names)} table objects with columns')
    return names[0]


#===============================================================================
def _table_object(label_dict: dict[str, Any]) -> dict[str, Any]:
    """The label's one table object with columns, as a dictionary."""
    table: dict[str, Any] = label_dict[_table_name(label_dict)]
    return table


#===============================================================================
def _columns(table: dict[str, Any]) -> list[Column]:
    """The columns of a table object, in label order."""
    columns = []
    for value in table.values():
        if not isinstance(value, dict) or value.get('OBJECT') != 'COLUMN':
            continue
        width = int(value['BYTES'])
        items = int(value.get('ITEMS', 1))
        item_bytes = int(value.get('ITEM_BYTES', width))
        item_offset = int(value.get('ITEM_OFFSET', item_bytes))
        fmt = value.get('FORMAT')
        columns.append(Column(name=value['NAME'],
                              start=int(value['START_BYTE']) - 1,
                              width=width,
                              items=items,
                              item_bytes=item_bytes,
                              item_offset=item_offset,
                              data_type=str(value['DATA_TYPE']),
                              fmt=None if fmt is None else str(fmt).strip('"')))
    return columns
