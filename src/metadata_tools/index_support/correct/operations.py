################################################################################
# correct/operations.py - Guarded corrections to a fixed-width PDS3 table.
################################################################################
"""Guarded corrections to a fixed-width PDS3 table.

Every operation checks what it is about to change before it changes it, and raises
instead of writing on anything it did not expect: a row it cannot find, an old value
that is not the one named, a value that does not fit, or a rule whose second run would
change its own result.
"""
import csv
import io
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from filecache import FCPath

from .table import FixedTable

Key = tuple[str, ...]

_CSV_FIELDS = ('volume', 'key', 'column', 'old', 'new', 'reason')


#===============================================================================
@dataclass(frozen=True)
class ValueCorrection:
    """One value to replace in one field of one row.

    Attributes:
        key: The key of the row (see :attr:`FixedTable.key_columns`).
        column: The column NAME.
        old: The value the field must hold now, compared without padding.
        new: The value to write; see
            :func:`~metadata_tools.index_support.correct.format_item`.
        reason: Why the value changes, e.g. the issue and item it answers.
        item: For a column with several items, which one, from 0.
        volume: The volume the row belongs to, for corrections read from a file that
            covers several volumes.
    """

    key: Key
    column: str
    old: str
    new: Any
    reason: str
    item: int | None = None
    volume: str = ''


#===============================================================================
@dataclass(frozen=True)
class Rule:
    """A named change applied to one column of every row, or of the rows given.

    Attributes:
        name: A name for the rule, used in counts and messages.
        column: The column NAME.
        fn: Receives the stripped values of the field's items and returns the new
            values, as many as it received.
        idempotent: True if a second run of `fn` on its own result changes nothing,
            which :func:`apply_rules` then checks on every row it changes. A rule that
            is not idempotent, such as a permutation, must be guarded by the caller so
            that it runs only once on a table.
        keys: The keys of the rows to change, or None for every row.
    """

    name: str
    column: str
    fn: Callable[[list[str]], list[str]]
    idempotent: bool = True
    keys: frozenset[Key] | None = None


#===============================================================================
@dataclass
class TableChanges:
    """The differences between a table before and after corrections.

    Attributes:
        fields: For each column (by its name after), how many rows changed in it.
        added: Keys found only after.
        removed: Keys found only before.
        moved: How many rows of both tables are at a different position.
        outside: How many rows of both tables differ in a byte outside every column,
            such as a quote, a comma or the record terminator.
    """

    fields: Counter[str]
    added: list[Key]
    removed: list[Key]
    moved: int
    outside: int


#===============================================================================
def reorder_rows(table: FixedTable, order: Sequence[Key]) -> int:
    """Put the rows of a table in a new order.

    Parameters:
        table: The table, changed in place.
        order: Every key of the table, once each, in the new order.

    Returns:
        How many rows moved.

    Raises:
        ValueError: If `order` repeats a key, or its keys are not exactly the table's.
    """
    if len(set(order)) != len(order):
        raise ValueError('the new order repeats a key')
    positions = table.key_map()
    if set(order) != set(positions):
        missing = sorted(set(positions) - set(order))[:5]
        extra = sorted(set(order) - set(positions))[:5]
        raise ValueError(f'the new order differs from the table: missing {missing}, '
                         f'not in the table {extra}')

    table.rows = [table.rows[positions[key]] for key in order]
    return sum(1 for i, key in enumerate(order) if positions[key] != i)


#===============================================================================
def apply_value_corrections(table: FixedTable,
                            corrections: Sequence[ValueCorrection]) -> int:
    """Replace values in a table, each only where it holds the expected old value.

    The table is changed only if every correction can be made: all are checked
    before any is written, and if a new value then does not fit, the rows written
    before it are restored. Only the items named are rewritten; the bytes of the other
    items of a field are left as they are.

    Parameters:
        table: The table, changed in place.
        corrections: The corrections.

    Returns:
        How many corrections were made.

    Raises:
        ValueError: If a key is not in the table, a column is not, an item is missing
            or out of range, a field does not hold the correction's old value, a new
            value does not fit, or two corrections name the same field.
    """
    positions = table.key_map()
    planned: dict[tuple[int, str], dict[int, Any]] = {}

    for c in corrections:
        if c.key not in positions:
            raise ValueError(f'no row has the key {c.key}')
        if c.column not in table.columns:
            raise ValueError(f'no column {c.column}')
        item = _item_index(c, table.columns[c.column].items)
        row = positions[c.key]
        items = planned.setdefault((row, c.column), {})
        if item in items:
            raise ValueError(f'two corrections for {c.column} of {c.key}')
        value = table.field(row, c.column)[item]
        if value != c.old.strip():
            raise ValueError(f'{c.column} of {c.key} is {value!r}, '
                             f'not {c.old.strip()!r}')
        items[item] = c.new

    with table.unchanged_on_error():
        for (row, column), items in planned.items():
            table.set_items(row, column, items)
    return len(corrections)


#===============================================================================
def read_corrections(path: str | Path | FCPath, *,
                     cumulative: bool = False) -> list[ValueCorrection]:
    """Read value corrections from a CSV file.

    The file has a header line and the columns ``volume``, ``key``, ``column``, ``old``,
    ``new`` and ``reason``, and optionally ``item`` (from 0; empty for a single value).
    The new value is kept as text, which :func:`apply_value_corrections` writes as given.

    Parameters:
        path: The CSV file.
        cumulative: True to key each correction by (volume, key), for a table that
            covers several volumes and is keyed by its volume and file columns; False
            to key it by (key,).

    Returns:
        The corrections, in file order.

    Raises:
        ValueError: If a needed column is missing from the header, or a record has fewer
            fields than the header.
    """
    text = FCPath(path).read_text(encoding='utf-8')
    reader = csv.DictReader(io.StringIO(text, newline=''))
    missing = [f for f in _CSV_FIELDS if f not in (reader.fieldnames or [])]
    if len(missing) > 0:
        raise ValueError(f'{path} lacks the columns {missing}')

    corrections = []
    for line in reader:
        if any(value is None for value in line.values()):
            raise ValueError(f'{path}: the record ending on line {reader.line_num} '
                             f'has too few fields')
        item = line.get('item', '')
        key = (line['volume'], line['key']) if cumulative else (line['key'],)
        corrections.append(ValueCorrection(key=key,
                                           column=line['column'],
                                           old=line['old'],
                                           new=line['new'],
                                           reason=line['reason'],
                                           item=int(item) if item not in ('', None)
                                           else None,
                                           volume=line['volume']))
    return corrections


#===============================================================================
def apply_rules(table: FixedTable, rules: Sequence[Rule]) -> Counter[str]:
    """Apply rules to a table.

    Parameters:
        table: The table, changed in place.
        rules: The rules, applied in order.

    Each rule sees the table as the rules before it left it, its keys included. Only
    the items a rule changes are rewritten. If any rule fails, the table is left as it
    was before the first.

    Returns:
        For each rule name, how many rows it changed.

    Raises:
        ValueError: If two rules have the same name, a rule's column is not in the
            table, a rule returns the wrong number of values or one that does not fit, a
            rule's keys are not all in the table, or an idempotent rule changes its own
            result.
    """
    names = [rule.name for rule in rules]
    repeated = sorted({name for name in names if names.count(name) > 1})
    if len(repeated) > 0:
        raise ValueError(f'rule names are repeated: {repeated}')

    counts: Counter[str] = Counter()
    with table.unchanged_on_error():
        for rule in rules:
            counts[rule.name] = _apply_rule(table, rule)
    return counts


#===============================================================================
def _apply_rule(table: FixedTable, rule: Rule) -> int:
    """Apply one rule to a table; return how many rows it changed."""
    if rule.column not in table.columns:
        raise ValueError(f'rule {rule.name}: no column {rule.column}')
    if rule.keys is None:
        rows: Sequence[int] = range(len(table.rows))
    else:
        positions = table.key_map()    # after the rules before this one
        unknown = sorted(rule.keys - set(positions))[:5]
        if len(unknown) > 0:
            raise ValueError(f'rule {rule.name}: keys not in the table {unknown}')
        rows = sorted(positions[k] for k in rule.keys)

    count = 0
    for row in rows:
        values = table.field(row, rule.column)
        new = _run_rule(rule, values)
        if new == values:
            continue
        if rule.idempotent and _run_rule(rule, new) != new:
            raise ValueError(f'rule {rule.name} changes its own result for '
                             f'{table.key(row)}')
        table.set_items(row, rule.column,
                        {k: v for k, (v, old) in enumerate(zip(new, values, strict=True))
                         if v != old})
        count += 1
    return count


#===============================================================================
def substitute(name: str, column: str, mapping: Mapping[str, str]) -> Rule:
    """A rule that replaces each item equal to a key of `mapping` by its value.

    Parameters:
        name: The rule's name.
        column: The column NAME.
        mapping: Old value to new value, both without padding. No new value may also
            be an old one, so that the rule is idempotent.

    Returns:
        The rule.

    Raises:
        ValueError: If a new value is also an old value.
    """
    chained = sorted(set(mapping.values()) & set(mapping))
    if len(chained) > 0:
        raise ValueError(f'rule {name}: values are also keys: {chained}')
    table = dict(mapping)
    return Rule(name=name, column=column,
                fn=lambda values: [table.get(v, v) for v in values])


#===============================================================================
def permute_items(name: str, column: str, order: Sequence[int], *,
                  keys: frozenset[Key] | None = None) -> Rule:
    """A rule that reorders the items of a field: new item k is old item order[k].

    A permutation is not idempotent, and cannot be recognized from the values once it
    has been applied, so the caller must make sure it runs only once on a table.

    Parameters:
        name: The rule's name.
        column: The column NAME.
        order: A permutation of range(ITEMS).
        keys: The keys of the rows to change, or None for every row.

    Returns:
        The rule.

    Raises:
        ValueError: If `order` is not a permutation of 0 to len(order) - 1; or, when the
            rule runs, if the column's ITEMS differs from len(order).
    """
    if sorted(order) != list(range(len(order))):
        raise ValueError(f'rule {name}: {list(order)} is not a permutation')
    order = list(order)

    def fn(values: list[str]) -> list[str]:
        if len(values) != len(order):
            raise ValueError(f'rule {name}: {column} has {len(values)} items, '
                             f'the permutation {len(order)}')
        return [values[k] for k in order]
    return Rule(name=name, column=column, idempotent=False, keys=keys, fn=fn)


#===============================================================================
def sort_members(name: str, column: str, *, sep: str = ',', joiner: str = ', ') -> Rule:
    """A rule that sorts the members of a list written in one character field.

    Parameters:
        name: The rule's name.
        column: The column NAME.
        sep: The separator between members, as read.
        joiner: The separator to write between them.

    Returns:
        The rule. Members are stripped, sorted alphabetically, and joined.
    """
    def fn(values: list[str]) -> list[str]:
        return [joiner.join(sorted(m.strip() for m in v.split(sep))) for v in values]
    return Rule(name=name, column=column, fn=fn)


#===============================================================================
def insert_rows(table: FixedTable, rows: Sequence[str], *,
                after: Key | None = None) -> int:
    """Insert rows into a table.

    The label's ROWS and FILE_RECORDS are updated when the table is written.

    Parameters:
        table: The table, changed in place.
        rows: The new rows, each exactly ROW_BYTES long and ending with the table's
            record terminator.
        after: The key of the row after which they go, in the order given; None to
            add them at the end.

    Returns:
        How many rows were inserted.

    Raises:
        ValueError: If a row has the wrong length or record terminator, a new key is
            already in the table or repeated among the new rows, or `after` is not in
            the table.
    """
    eol = table.record_terminator()
    for row in rows:
        if len(row) != table.row_bytes:
            raise ValueError(f'a new row is {len(row)} bytes, not {table.row_bytes}')
        body = row[:len(row) - len(eol)]
        if not row.endswith(eol) or '\r' in body or '\n' in body:
            raise ValueError(f'a new row does not end with the record terminator '
                             f'{eol!r}: {row!r}')

    old = list(table.rows)
    positions = table.key_map()
    if after is not None and after not in positions:
        raise ValueError(f'no row has the key {after}')
    at = len(old) if after is None else positions[after] + 1
    table.rows = old[:at] + list(rows) + old[at:]

    new_keys = [table.key(i) for i in range(at, at + len(rows))]
    clash = sorted(set(new_keys) & set(positions))
    if len(clash) > 0 or len(set(new_keys)) != len(new_keys):
        table.rows = old
        raise ValueError(f'new rows repeat a key: {clash or new_keys}')
    return len(rows)


#===============================================================================
def compare_tables(before: FixedTable, after: FixedTable) -> TableChanges:
    """Compare a table before and after corrections, row by row, matched by key.

    Parameters:
        before: The table as it was.
        after: The corrected table. Its columns may have new names but must lie in the
            same bytes as before.

    Returns:
        The differences.

    Raises:
        ValueError: If the tables differ in ROW_BYTES or in their column positions.
    """
    old_columns = list(before.columns.values())
    new_columns = list(after.columns.values())
    if before.row_bytes != after.row_bytes or \
            [c.spans() for c in old_columns] != [c.spans() for c in new_columns]:
        raise ValueError('the tables differ in their layout')

    covered = [False] * after.row_bytes
    for column in new_columns:
        for (a, b) in column.spans():
            covered[a:b] = [True] * (b - a)

    old_positions = before.key_map()
    new_positions = after.key_map()
    changes = TableChanges(fields=Counter(),
                           added=[k for k in new_positions if k not in old_positions],
                           removed=[k for k in old_positions if k not in new_positions],
                           moved=0,
                           outside=0)

    for key, i in old_positions.items():
        if key not in new_positions:
            continue
        j = new_positions[key]
        changes.moved += int(i != j)
        old_row = before.rows[i]
        new_row = after.rows[j]
        if old_row == new_row:
            continue
        for old_column, new_column in zip(old_columns, new_columns, strict=True):
            if before.field(i, old_column.name, raw=True) != \
                    after.field(j, new_column.name, raw=True):
                changes.fields[new_column.name] += 1
        if any(old_row[k] != new_row[k] for k in range(len(old_row)) if not covered[k]):
            changes.outside += 1
    return changes


#===============================================================================
def _item_index(correction: ValueCorrection, items: int) -> int:
    """The item a correction names, from 0.

    Raises:
        ValueError: If a column of several items gets no item, or the item is out of
            range.
    """
    if correction.item is None:
        if items != 1:
            raise ValueError(f'{correction.column} has {items} items; name one')
        return 0
    if not 0 <= correction.item < items:
        raise ValueError(f'{correction.column} has no item {correction.item}')
    return correction.item


#===============================================================================
def _run_rule(rule: Rule, values: list[str]) -> list[str]:
    """Run a rule on the values of one field and check it returns as many."""
    new = [str(v).strip() for v in rule.fn(list(values))]
    if len(new) != len(values):
        raise ValueError(f'rule {rule.name} returned {len(new)} values for '
                         f'{len(values)} items')
    return new
