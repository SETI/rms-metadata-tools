=====================
Index table subsystem
=====================

Overview
========

The index subsystem builds supplemental index tables: extra columns appended to
a project's corrected index file, one row per data product. It is implemented in
:mod:`metadata_tools.index_support` and produces output through
:func:`~metadata_tools.index_support.process_index`.

Entry point and walk
====================

:func:`~metadata_tools.index_support.process_index` parses the template name to
find the host and index type, parses the command line through
:func:`~metadata_tools.index_support.get_args` (built on
:func:`~metadata_tools.common.get_common_args`), and calls the private
``_create_index`` helper. That helper walks the volume tree, and for each
directory that matches the volume glob it constructs an
:class:`~metadata_tools.index_support.IndexTable` and calls
:meth:`~metadata_tools.index_support.IndexTable.create`. A ``__skip`` directory
anywhere in the path is ignored, which keeps test fixtures out of a run.

IndexTable
==========

:class:`~metadata_tools.index_support.IndexTable` describes one volume's index.
Construction reads the column definitions ("stubs") from the supplemental label
template: each stub records the column ``NAME``, Fortran ``FORMAT``, ``ITEMS``
count, and null constant. The file list comes from the primary (corrected) index
file when one exists, or from a recursive scan of the volume's label files
when the table being built *is* the primary index. The label suffix is the one
the host's glob ends with (``.LBL`` if the glob gives none).

:meth:`~metadata_tools.index_support.IndexTable.create` iterates the files and
calls :meth:`~metadata_tools.index_support.IndexTable.add`, which reads each PDS3
label into a dictionary and formats one value per column. Columns that never
receive a non-null value across the whole run are collected in ``unused`` and
logged as a warning.

The value-resolution contract
=============================

For each column, ``_index_one_value`` decides where the value comes from, in
this order:

#. A built-in key function named ``key__<name>`` defined in
   :mod:`metadata_tools.index_support` (for example
   :func:`~metadata_tools.index_support.key__volume_id` and
   :func:`~metadata_tools.index_support.key__file_specification_name`).
#. A host key function ``key__<name>`` defined in the host's ``index_config``
   module.
#. Otherwise, the value is taken straight from the PDS3 label dictionary.

A key function receives the label path and the label dictionary and returns the
value to write. Returning ``None`` inserts the column's null constant; if no null
constant is defined for that column, a ``ValueError`` is raised. The lookup is
explicit (not exception-driven), so an error raised *inside* a key function
propagates rather than being swallowed. This is the primary extension point for
index tables; see :doc:`dev_guide_extending`.

Formatting
==========

Values are written with Fortran format codes through the ``fortranformat``
library. ``_format_column`` handles multi-item columns (the ``ITEMS`` count),
cleans up strings (collapsing whitespace and stripping embedded quotes), and
falls back to an overflow representation when a value does not fit. Character
columns are quoted.

Correcting existing tables
==========================

:mod:`metadata_tools.index_support.correct` corrects index tables that already
exist, such as a mission's primary index, which this package does not generate.
The operations are generic; the corrections themselves are mostly made once per
collection. So each collection's corrections are a script in
``scripts/corrections/`` that calls the module, and the script stays in the
repository as the record of what was changed and why. There is no command-line
entry point and no host hook.

:class:`~metadata_tools.index_support.correct.FixedTable` holds a fixed-width
table and its detached label as text. Each field is located by the byte
positions its label gives (``START_BYTE``, ``BYTES``, ``ITEMS``, ``ITEM_BYTES``,
``ITEM_OFFSET``), so a correction changes only the bytes of the field it names
and every row keeps its length. A table read and written unchanged is
byte-identical, and a table is never written over the files it was read from.
Rows are identified by the values of the key columns the caller names, for
example ``FILE_SPECIFICATION_NAME``, or ``VOLUME_ID`` with it for a cumulative
table.

Every operation checks what it is about to change and raises ``ValueError``,
without writing, on anything it did not expect. A batch that fails partway
leaves the table as it was, and a correction to one item of a field leaves the
bytes of its other items alone. A label whose columns overlap, start before the
row, or reach past their field or the row is refused when it is read.

- :func:`~metadata_tools.index_support.correct.reorder_rows` puts the rows in a
  new order, given as every key of the table once each.
- :func:`~metadata_tools.index_support.correct.apply_value_corrections` replaces
  a value only where the field holds the expected old value. All corrections are
  checked before any is written. Values worked out from product labels or with
  SPICE are computed once by a helper script and pinned in a CSV file, which
  :func:`~metadata_tools.index_support.correct.read_corrections` reads, so a
  correction run needs neither.
- :func:`~metadata_tools.index_support.correct.apply_rules` applies named rules
  to a column, such as
  :func:`~metadata_tools.index_support.correct.substitute`. An idempotent rule
  must leave its own result unchanged, which is checked on every row it changes.
  A rule that is not, such as
  :func:`~metadata_tools.index_support.correct.permute_items`, cannot be
  recognized once applied, so the script must make sure it runs only once.
- :func:`~metadata_tools.index_support.correct.insert_rows` adds rows whose keys
  are new; the label's ``ROWS`` and ``FILE_RECORDS`` follow when it is written.
- :func:`~metadata_tools.index_support.correct.edit_label` sets, inserts,
  renames or removes one keyword, at the top level, in the table object, or in
  one column. It edits the label as text, so every line it does not name is
  left as it was, unlike a tool that rebuilds the whole label.

:func:`~metadata_tools.index_support.correct.compare_tables` compares a table
before and after, matched by key. A script uses it as its gate: the changes must
lie only in the columns it meant to change, in the expected numbers of rows,
with no change to the bytes between fields.

API reference
=============

See :doc:`api/index_support`.
