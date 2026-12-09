################################################################################
# correct/table.py - A fixed-width PDS3 table and its label, edited as text.
################################################################################
"""A fixed-width PDS3 table and its label, edited as text.

The table is held as its rows of text. Each field is located by the byte positions its
label gives (START_BYTE, BYTES, ITEMS, ITEM_BYTES, ITEM_OFFSET), so a correction changes
only the bytes of the field it names and every row keeps its length.
"""
import itertools
import os
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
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
                column is not in it, the layout is not valid (see :meth:`edit_label`),
                the table pointer gives an offset, the table text is not a whole number
                of rows, its row count differs from the label's ROWS, or two rows have
                the same key.
        """
        self.label = label
        self.label_path = label_path
        self.key_columns = tuple(key_columns)
        self._set_layout(_Layout.parse(label, self.key_columns))
        self._source_table_name = self.table_name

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
        one, are set to the new count first. Both files are encoded before either is
        written.

        Parameters:
            label_path: Where to write the label; the table goes in the same directory.

        Raises:
            ValueError: If the label or the table would be written over the label or the
                table this one was read from, or the two would be the same file, or the
                text cannot be encoded.
        """
        label_path = FCPath(label_path)
        table_path = label_path.parent / self.table_name
        if _same_file(label_path, table_path):
            raise ValueError(f'the label and the table would both be {label_path}')
        if self.label_path is not None:
            sources = (self.label_path, self.label_path.parent / self._source_table_name)
            for target in (label_path, table_path):
                if any(_same_file(target, source) for source in sources):
                    raise ValueError(f'refusing to write over the input {target}')

        if len(self.rows) != self._label_rows:
            count = str(len(self.rows))
            edits = [LabelEdit('ROWS', 'set', value=count, in_table=True)]
            if 'FILE_RECORDS' in self._label_dict:
                edits.append(LabelEdit('FILE_RECORDS', 'set', value=count))
            self.edit_label(edits)

        label_bytes = _encode(self.label, 'the label')
        table_bytes = _encode(''.join(self.rows), 'the table')
        label_path.write_bytes(label_bytes)
        table_path.write_bytes(table_bytes)

    #===========================================================================
    def edit_label(self, edits: list[LabelEdit]) -> None:
        """Edit the label and read the column layout again from the result.

        Parameters:
            edits: The edits, applied in order.

        The table is unchanged if any edit fails or the result is refused.

        Raises:
            ValueError: If an edit fails (see :func:`edit_label`), or the edited label
                changes ROW_BYTES, no longer covers every key column, gives the table
                pointer an offset, starts a column before the row, places an item
                outside its column, lets two columns or items share a byte, or puts a
                column past the end of the row.
        """
        label = edit_label_all(self.label, edits)
        layout = _Layout.parse(label, self.key_columns)
        if layout.row_bytes != self.row_bytes:
            raise ValueError(f'the edits change ROW_BYTES from {self.row_bytes} to '
                             f'{layout.row_bytes}')
        self.label = label
        self._set_layout(layout)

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
        """The index of each row, from 0, by its key.

        Raises:
            ValueError: If two rows have the same key.
        """
        positions: dict[tuple[str, ...], int] = {}
        for i, key in enumerate(self.keys()):
            if key in positions:
                raise ValueError(f'two rows have the key {key}')
            positions[key] = i
        return positions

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
                fit its item. The row is then unchanged.
        """
        column = self.columns[name]
        if len(values) != column.items:
            raise ValueError(f'{name} has {column.items} items; got {len(values)} values')
        self.set_items(row, name, dict(enumerate(values)))

    #===========================================================================
    def set_items(self, row: int, name: str, values: Mapping[int, Any]) -> None:
        """Write some items of one field; the bytes of the others are left as they are.

        Parameters:
            row: The row index, from 0.
            name: The column NAME.
            values: The new value of each item to write, by its index from 0; see
                :func:`format_item`.

        Raises:
            KeyError: If the table has no such column.
            ValueError: If an item is out of range or a value does not fit its item.
                The row is then unchanged.
        """
        column = self.columns[name]
        spans = column.spans()
        text = self.rows[row]
        for item, value in values.items():
            if not 0 <= item < column.items:
                raise ValueError(f'{name} has no item {item}')
            (a, b) = spans[item]
            text = text[:a] + format_item(column, value) + text[b:]
        self.rows[row] = text

    #===========================================================================
    @contextmanager
    def unchanged_on_error(self) -> Iterator[None]:
        """Restore the rows if the body raises, so a failed batch changes nothing."""
        rows = list(self.rows)
        try:
            yield
        except BaseException:
            self.rows = rows
            raise

    #===========================================================================
    def record_terminator(self) -> str:
        """The record terminator the rows end with: CRLF, LF, or none."""
        if len(self.rows) == 0 or not self.rows[0].endswith('\n'):
            return ''
        return '\r\n' if self.rows[0].endswith('\r\n') else '\n'

    #===========================================================================
    def _set_layout(self, layout: '_Layout') -> None:
        """Take the table pointer, ROWS, ROW_BYTES and columns from a parsed layout."""
        self._label_dict = layout.label_dict
        self.table_name = layout.table_name
        self.row_bytes = layout.row_bytes
        self._label_rows = layout.label_rows
        self.columns = layout.columns

    #===========================================================================
    def _check_keys(self) -> None:
        """Raise ValueError if two rows have the same key."""
        self.key_map()


#===============================================================================
@dataclass(frozen=True)
class _Layout:
    """What a label says about its table: pointer, ROWS, ROW_BYTES and columns."""

    label_dict: dict[str, Any]
    table_name: str
    row_bytes: int
    label_rows: int
    columns: dict[str, Column]

    #===========================================================================
    @classmethod
    def parse(cls, label: str, key_columns: Sequence[str]) -> '_Layout':
        """Read and check the layout of a label, without changing any table.

        Raises:
            ValueError: As for :meth:`FixedTable.edit_label`.
        """
        label_dict = PdsLabel.from_string(label).as_dict()
        table = _table_object(label_dict)
        layout = cls(label_dict=label_dict,
                     table_name=_table_pointer(label_dict),
                     row_bytes=int(table['ROW_BYTES']),
                     label_rows=int(table['ROWS']),
                     columns={c.name: c for c in _columns(table)})

        missing = [k for k in key_columns if k not in layout.columns]
        if len(missing) > 0:
            raise ValueError(f'key columns not in the label: {missing}')

        spans = []
        for column in layout.columns.values():
            if column.start < 0:
                raise ValueError(f'column {column.name} starts before the row')
            for (a, b) in column.spans():
                if a < column.start or b > column.start + column.width:
                    raise ValueError(f'an item of column {column.name} lies outside '
                                     f'its field')
                spans.append((a, b, column.name))
            if column.start + column.width > layout.row_bytes:
                raise ValueError(f'column {column.name} lies outside the row')
        spans.sort()
        for (_, end, name), (start, _, other) in itertools.pairwise(spans):
            if start < end:
                raise ValueError(f'columns {name} and {other} share bytes')
        return layout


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
        ValueError: If the value does not fit, or cannot be encoded in one byte per
            character.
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
    _encode(text, f'the value {value!r} of {column.name}')
    return text


#===============================================================================
def _table_pointer(label_dict: dict[str, Any]) -> str:
    """The file name the label's table pointer gives.

    Raises:
        ValueError: If the label has no single table pointer to a separate file, or the
            pointer gives an offset into that file.
    """
    name = _table_name(label_dict)
    pointer = label_dict.get('^' + name)
    if not isinstance(pointer, str):
        raise ValueError(f'^{name} does not name a separate table file')
    if '^' + name + '_offset' in label_dict:
        raise ValueError(f'^{name} gives an offset into {pointer}, which is not handled')
    return pointer


#===============================================================================
def _encode(text: str, what: str) -> bytes:
    """Encode text as the table's bytes.

    Raises:
        ValueError: If a character has no one-byte encoding.
    """
    try:
        return text.encode(_ENCODING)
    except UnicodeEncodeError as err:
        raise ValueError(f'{what} has a character that cannot be written: '
                         f'{text[err.start:err.end]!r}') from err


#===============================================================================
def _same_file(a: FCPath, b: FCPath) -> bool:
    """True if two paths name the same file, following links for local paths."""
    if a.is_local() and b.is_local():
        return os.path.realpath(a.as_posix()) == os.path.realpath(b.as_posix())
    return a.as_posix() == b.as_posix()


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
