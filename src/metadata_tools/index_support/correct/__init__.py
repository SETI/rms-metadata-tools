"""Guarded corrections to existing fixed-width PDS3 index tables and their labels.

This package corrects tables that already exist, rather than generating them. Its main
use is a mission's primary index, which this package does not produce but which our
supplemental indexes, geometry tables and OPUS all depend on. Errors in those indexes
(wrong clock counts, rows out of order, bad null values, mislabeled columns) are found
by reviews such as SETI/rms-data-projects#253, #255, #257, #258, #260 and #262. The
same operations also serve a supplemental or cumulative index that only needs
reordering or a few values changed.

The operations are generic, but each collection's corrections are mostly made once. So
there is no command-line entry point and no host hook. Each collection's corrections
are a script in ``scripts/corrections/`` that calls this package. The script stays in
the repository as the record of what was changed and why, and can be rerun on a fresh
copy of the original tree.

How it works
============

**Tables are edited as text, field by field.** :class:`FixedTable` reads a detached
PDS3 label and the fixed-width ASCII table its pointer names. It reads the column layout
from the label with pdsparser: ``START_BYTE``, ``BYTES``, ``ITEMS``, ``ITEM_BYTES``,
``ITEM_OFFSET``, ``DATA_TYPE`` and ``FORMAT``, plus ``ROWS`` and ``ROW_BYTES``. It holds
the label as its text, and the table as a list of rows, each a string with its record
terminator. A field is the bytes its label gives (inside the quotes, for a character
column), so a correction changes only the bytes of the field it names. Every row keeps
its length, and the quotes, commas and terminators between fields are never touched.

**Values are written at the field's width.** :func:`format_item` writes a value given
as text exactly as given, stripped, then left-justified in a character, time or date
column and right-justified otherwise. It writes a number with the column's Fortran
``FORMAT``. A value that does not fit is refused, as is one the format can only write
as asterisks.

**Rows are found by key.** The caller names the key columns, usually
``FILE_SPECIFICATION_NAME`` or ``FILE_NAME``, or ``VOLUME_ID`` with it for a cumulative
table. A row's key is the tuple of those fields' stripped values. Keys must be unique.

**Every operation checks before it writes.** Each one raises ``ValueError``, without
writing, on anything it did not expect: a key not in the table, an old value that is not
the one named, a value that does not fit, or a rule whose second run would change its
own result. A batch that fails partway leaves the table as it was before the batch. A
correction to one item rewrites only that item, not the others of its field. A
correction script therefore makes exactly the changes it names, or stops.

**The layout is checked when it is read.** A label whose column starts before the row
or ends past it, whose item lies outside its column, whose columns share a byte, or
whose table pointer gives an offset is refused, by the constructor and by
:meth:`FixedTable.edit_label` alike. A refused label edit leaves the table unchanged.

**Nothing is written over its input.** :meth:`FixedTable.write` refuses to write the
label or the table over the label or the table it read, by any path, and refuses a
label path that is the table's own name. It encodes both files before writing either.
A table read and written with no changes is byte-identical to the original.

The corrections
===============

- :func:`reorder_rows` puts the rows in a new order, given as every key of the table,
  once each. Examples: the UVIS and VIMS supplements, put into the order of their
  primary indexes, and a New Horizons LORRI index whose rows are out of order.
- :func:`apply_value_corrections` replaces one value in one field of one row, only where
  the field holds the expected old value. Each :class:`ValueCorrection` names the row's
  key, the column, the item for a column of several items, the old value, the new value
  and the reason. All corrections are checked before any is written. Examples: six UVIS
  clock counts with a tick field of 324 that the product labels give as 224, and Galileo
  compression ratios read from the product labels.
- :func:`read_corrections` reads value corrections from a CSV file with the columns
  ``volume, key, column, old, new, reason`` and an optional ``item``. Values that come
  from product labels or are computed with SPICE are worked out once by a helper script
  and pinned in such a file, so the correction run itself reads no product label and
  loads no kernel.
- :func:`apply_rules` applies named :class:`Rule` objects to a column, in every row or
  in the rows given. A rule receives a field's stripped item values and returns the new
  ones. Three are provided:

  - :func:`substitute` replaces each item equal to one of the given values, e.g.
    ``DATA_SET_ID`` V1.0 to V1.1, or a fill value to the column's null constant;
  - :func:`permute_items` reorders a field's items, e.g. Cassini ISS parameters written
    in the wrong item order;
  - :func:`sort_members` sorts the members of a list written in one character field,
    e.g. a Cassini ISS observation type.

  A script can define its own rule for anything else, such as padding a clock count's
  tick field. A rule marked idempotent must leave its own result unchanged, which is
  checked on every row it changes. A permutation is not idempotent and cannot be
  recognized once applied, so the script must make sure it runs only once on a table.
- :func:`insert_rows` adds whole rows, e.g. the ten Galileo REDO rows taken from the
  volume's own index. The new keys must not already be in the table. When the table is
  written, the label's ``ROWS``, and its ``FILE_RECORDS`` if it has one, follow the new
  row count.
- :func:`edit_label` (or :meth:`FixedTable.edit_label`, which then reads the layout
  again) sets, inserts, renames or removes one keyword, described by a
  :class:`LabelEdit`. It works at the top level of the label, in the table object, or
  in the COLUMN object with a given NAME. The keyword must occur exactly once in that
  scope, or, for an insert, not at all. Examples: removing a ``NULL_CONSTANT`` of 0,
  inserting instrument keywords, renaming a column by setting its ``NAME``, and
  correcting a ``BYTES`` that disagrees with the table. Only the lines of the
  statement named change. A new or renamed statement is aligned with its neighbors
  and uses the label's own line terminator, and the edited label must still parse.
  An edit that would change ``ROW_BYTES`` is refused.
- :func:`compare_tables` compares a table before and after, matching rows by key, and
  returns a :class:`TableChanges`: how many rows changed in each column, which keys
  were added or removed, how many rows moved, and how many rows differ in a byte
  between fields. A script uses it as its gate. The changes must lie only in the
  columns it meant to change, in the expected numbers of rows, with no change between
  fields.

A correction script
===================

A script reads each volume's table, applies its corrections, checks the result and
writes it to a new tree::

    from metadata_tools.index_support.correct import (FixedTable, LabelEdit,
        apply_rules, apply_value_corrections, compare_tables, read_corrections,
        substitute)

    key = ('FILE_SPECIFICATION_NAME',)
    before = FixedTable.read(f'{tree}/{vol}/{vol}_index.lbl', key_columns=key)
    table = FixedTable.read(f'{tree}/{vol}/{vol}_index.lbl', key_columns=key)

    table.edit_label([LabelEdit('NULL_CONSTANT', 'remove',
                                column='EXPOSURE_DURATION')])
    apply_rules(table, [substitute('258-9', 'DATA_SET_ID',
                                   {'GO-J/JSA-SSI-2-REDR-V1.0':
                                    'GO-J/JSA-SSI-2-REDR-V1.1'})])
    apply_value_corrections(table, [c for c in read_corrections(csv_path)
                                    if c.volume == vol])

    # expected[vol] is the script's own count for each column, e.g.
    # Counter({'DATA_SET_ID': 412, 'COMPRESSION_RATIO': 31})
    changes = compare_tables(before, table)
    if (changes.fields != expected[vol] or changes.outside != 0 or changes.moved != 0
            or changes.added or changes.removed):
        raise RuntimeError(f'{vol}: unexpected changes {changes}')
    table.write(f'{out}/{vol}/{vol}_index.lbl')

The gate compares the counts with the volume's expected ones, not only the columns, so
a volume that needed a correction and did not get one stops the run. It raises rather
than asserts, so it still runs under ``python -O``.

Limits
======

- Only fixed-width ASCII tables in a separate file named by the label's pointer, with
  one table object per label, are handled. Attached tables are not.
- Every row keeps its length (an edit that changes ``ROW_BYTES`` is refused), so a
  value wider than its field cannot be written. That needs the table rebuilt, which
  this package does not do.
- Label edits are made on the text, one statement at a time. The statement scanner in
  ``correct/label.py`` finds where each statement starts and ends, because pdsparser
  does not keep the positions of what it parses. pdsparser
  also cannot write a label back without rewriting its layout.
"""
from metadata_tools.index_support.correct.label import (
    LabelEdit,
    edit_label,
    edit_label_all,
)
from metadata_tools.index_support.correct.operations import (
    Rule,
    TableChanges,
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
from metadata_tools.index_support.correct.table import Column, FixedTable, format_item

__all__ = [
    'Column',
    'FixedTable',
    'LabelEdit',
    'Rule',
    'TableChanges',
    'ValueCorrection',
    'apply_rules',
    'apply_value_corrections',
    'compare_tables',
    'edit_label',
    'edit_label_all',
    'format_item',
    'insert_rows',
    'permute_items',
    'read_corrections',
    'reorder_rows',
    'sort_members',
    'substitute',
]
