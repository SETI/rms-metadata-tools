################################################################################
# correct/label.py - Edit one keyword of a PDS3 label in place, as text.
################################################################################
"""Edit one keyword of a PDS3 label in place, as text.

Each edit touches only the lines of the statement it names, so the rest of the label, its
layout, wording and line terminators included, is left exactly as it was. A label tool
that rebuilds the whole label would also rewrite what is not broken.
"""
from dataclasses import dataclass
from typing import Literal

from pdsparser import PdsLabel, PdsSyntaxError

LabelAction = Literal['set', 'insert', 'rename', 'remove']

_STRUCTURE_KEYWORDS = frozenset({'OBJECT', 'END_OBJECT', 'GROUP', 'END_GROUP'})
_OPENERS = frozenset({'OBJECT', 'GROUP'})
_CLOSERS = frozenset({'END_OBJECT', 'END_GROUP'})


#===============================================================================
@dataclass(frozen=True)
class LabelEdit:
    """One change to one keyword of a PDS3 label.

    The edit applies in one scope: the COLUMN object whose NAME is `column`; else the
    table object, if `in_table` is True; else the top level of the label, outside every
    object. Within its scope the keyword must occur exactly once (``set``, ``rename``,
    ``remove``) or not at all (``insert``).

    Attributes:
        keyword: The keyword to change, e.g. ``NULL_CONSTANT``.
        action: ``set`` replaces the value; ``insert`` adds the statement; ``rename``
            changes the keyword and keeps the value; ``remove`` deletes the statement.
        value: The new value for ``set`` and ``insert``, exactly as it is to appear in
            the label, quotes included (e.g. ``'"SOLID STATE IMAGER"'`` or ``'-1.E32'``).
            A value spanning several lines contains newlines.
        new_keyword: The new keyword for ``rename``.
        column: The NAME of the COLUMN object to edit.
        in_table: True to edit the table object itself (e.g. its ROWS), not a column.
        after: For ``insert``, the keyword in the same scope after whose statement the
            new one goes. If None, the new statement follows the scope's last simple
            statement before its first nested object.
    """

    keyword: str
    action: LabelAction
    value: str | None = None
    new_keyword: str | None = None
    column: str | None = None
    in_table: bool = False
    after: str | None = None


#===============================================================================
@dataclass(frozen=True)
class _Statement:
    """One statement of a label: its keyword, its lines and the object it is in."""

    keyword: str
    first: int          # index of its first line
    end: int            # index one past its last line
    owner: int | None   # index in the statement list of the enclosing OBJECT/GROUP
    value: str          # value text, lines joined with newlines


#===============================================================================
def edit_label(text: str, edit: LabelEdit) -> str:
    """Apply one edit to the text of a PDS3 label.

    Parameters:
        text: The label text.
        edit: The edit to make.

    Returns:
        The edited label text. Every line not part of the edited statement is unchanged,
        and new lines use the label's own line terminator. A new or renamed statement
        is aligned with its neighbor: same indentation, its ``=`` in the same column.

    Raises:
        ValueError: If the scope cannot be found or is not unique; if the keyword is
            missing (or, for ``insert``, already present) or occurs more than once in
            the scope; if a needed ``value`` or ``new_keyword`` is missing; if the new
            keyword of a ``rename`` already exists in the scope; if the keyword is a
            structural one (OBJECT, END_OBJECT, GROUP, END_GROUP); or if the edited label
            does not parse.
    """
    result = _apply(text, edit)
    _check_parses(result, edit)
    return result


#===============================================================================
def edit_label_all(text: str, edits: list[LabelEdit]) -> str:
    """Apply several edits to the text of a PDS3 label, in order.

    Each edit's own checks run as it is applied, but the label is parsed only once,
    after the last edit, since a full parse costs far more than an edit. If that parse
    fails, or an edit's own checks fail, the edits before it are applied again one by
    one, each parsed, to name the first that breaks the label.

    Parameters:
        text: The label text.
        edits: The edits to make; each sees the result of the ones before it.

    Returns:
        The edited label text.

    Raises:
        ValueError: As for :func:`edit_label`, from the first edit that fails.
    """
    result = text
    for k, edit in enumerate(edits):
        try:
            result = _apply(result, edit)
        except ValueError:
            # An earlier edit may have broken the label first; if so, name that one.
            _replay(text, edits[:k])
            raise
    if len(edits) == 0:
        return result
    try:
        PdsLabel.from_string(result)
    except PdsSyntaxError as err:
        # The replay ends with the same text, so one of its parses must fail.
        _replay(text, edits)
        raise ValueError('the label does not parse after the edits') from err
    return result


#===============================================================================
def _replay(text: str, edits: list[LabelEdit]) -> None:
    """Apply edits one by one, parsing after each, to raise at the first that breaks.

    Parameters:
        text: The label text before the edits.
        edits: The edits to replay.

    Raises:
        ValueError: From the first edit after which the label does not parse.
    """
    for edit in edits:
        text = edit_label(text, edit)


#===============================================================================
def _check_parses(text: str, edit: LabelEdit) -> None:
    """Raise ValueError if a label does not parse after an edit."""
    try:
        PdsLabel.from_string(text)
    except PdsSyntaxError as err:
        raise ValueError(f'the label does not parse after editing {edit.keyword} in '
                         f'{_describe(edit)}') from err


#===============================================================================
def _apply(text: str, edit: LabelEdit) -> str:
    """Apply one edit, with every check of :func:`edit_label` but the final parse."""
    if edit.keyword in _STRUCTURE_KEYWORDS:
        raise ValueError(f'cannot edit the structural keyword {edit.keyword}')

    lines = text.splitlines(keepends=True)
    eol = _line_terminator(lines)
    statements = _scan(lines)
    owner = _scope_owner(statements, edit)
    scope = [s for s in statements
             if s.owner == owner and s.keyword not in _STRUCTURE_KEYWORDS]
    matches = [s for s in scope if s.keyword == edit.keyword]
    where = _describe(edit)

    if edit.action == 'insert':
        if len(matches) != 0:
            raise ValueError(f'{edit.keyword} is already in {where}')
        if edit.value is None:
            raise ValueError(f'insert of {edit.keyword} needs a value')
        anchor = _insert_anchor(statements, owner, edit, where=where)
        new = _statement_lines(lines[anchor.first], edit.keyword, edit.value, eol=eol)
        lines[anchor.end:anchor.end] = new

    else:
        if len(matches) != 1:
            raise ValueError(f'{edit.keyword} occurs {len(matches)} times in {where}')
        statement = matches[0]

        if edit.action == 'set':
            if edit.value is None:
                raise ValueError(f'set of {edit.keyword} needs a value')
            new = _statement_lines(lines[statement.first], edit.keyword, edit.value,
                                   eol=eol)
            lines[statement.first:statement.end] = new

        elif edit.action == 'rename':
            if edit.new_keyword is None:
                raise ValueError(f'rename of {edit.keyword} needs a new_keyword')
            if any(s.keyword == edit.new_keyword for s in scope):
                raise ValueError(f'{edit.new_keyword} is already in {where}')
            first = lines[statement.first]
            rest = first[first.index('=') + 1:]
            lines[statement.first] = _head(first, edit.new_keyword) + '=' + rest

        else:
            del lines[statement.first:statement.end]

    return ''.join(lines)


#===============================================================================
def _line_terminator(lines: list[str]) -> str:
    """The line terminator of a label: that of its first line, or CRLF if it has none."""
    if len(lines) > 0 and not lines[0].endswith('\r\n') and lines[0].endswith('\n'):
        return '\n'
    return '\r\n'


#===============================================================================
def _scan(lines: list[str]) -> list[_Statement]:
    """Split a label into its statements, each with the object that contains it.

    Parameters:
        lines: The label's lines, terminators included.

    Returns:
        The statements in order, up to the END statement.

    Raises:
        ValueError: If a value is not closed before the end of the label, or the
            OBJECT/GROUP nesting does not balance.
    """
    statements: list[_Statement] = []
    stack: list[int] = []
    i = 0
    while i < len(lines):
        body = lines[i].strip()
        if body == 'END':
            break
        if body == '' or body.startswith('/*') or '=' not in body:
            i += 1
            continue

        keyword, _, value = body.partition('=')
        keyword = keyword.strip()
        value = value.strip()
        end = i + 1
        while not _complete(value):
            if end >= len(lines):
                raise ValueError(f'value of {keyword} is not closed')
            value += '\n' + lines[end].rstrip('\r\n')
            end += 1

        owner = stack[-1] if len(stack) > 0 else None
        statements.append(_Statement(keyword=keyword, first=i, end=end, owner=owner,
                                     value=value))
        if keyword in _OPENERS:
            stack.append(len(statements) - 1)
        elif keyword in _CLOSERS:
            if len(stack) == 0:
                raise ValueError(f'unmatched {keyword}')
            stack.pop()
        i = end

    if len(stack) != 0:
        raise ValueError('an OBJECT or GROUP is not closed')
    return statements


#===============================================================================
def _complete(value: str) -> bool:
    """True if a value has no open quote, bracket, brace or parenthesis.

    A comment, ``/*`` outside quotes, runs to its ``*/`` or to the end of its line,
    as pdsparser reads it.
    """
    depth = 0
    in_double = in_single = in_comment = False
    i = 0
    while i < len(value):
        c = value[i]
        if in_comment:
            if value.startswith('*/', i):
                in_comment = False
                i += 1
            elif c == '\n':
                in_comment = False
        elif in_double:
            in_double = c != '"'
        elif in_single:
            in_single = c != "'"
        elif c == '"':
            in_double = True
        elif c == "'":
            in_single = True
        elif value.startswith('/*', i):
            in_comment = True
            i += 1
        elif c in '({[':
            depth += 1
        elif c in ')}]':
            depth -= 1
        i += 1
    return not (in_double or in_single) and depth <= 0


#===============================================================================
def _scope_owner(statements: list[_Statement], edit: LabelEdit) -> int | None:
    """The object statement that opens the scope an edit names.

    Parameters:
        statements: All statements of the label.
        edit: The edit, naming a column, the table, or (neither) the top level.

    Returns:
        The index in `statements` of the OBJECT statement of the column or table, or
        None for the top level.

    Raises:
        ValueError: If the column or the table object is missing or not unique.
    """
    if edit.column is not None:
        found = [i for i, s in enumerate(statements)
                 if _opens_column(s)
                 and _name_of(statements, i) == edit.column]
        if len(found) != 1:
            raise ValueError(f'{len(found)} COLUMN objects are named {edit.column}')
        return found[0]

    if edit.in_table:
        holders = {s.owner for s in statements
                   if _opens_column(s)}
        tables = [h for h in holders if h is not None and statements[h].owner is None]
        if len(tables) != 1:
            raise ValueError(f'the label has {len(tables)} table objects with columns')
        return tables[0]

    return None


#===============================================================================
def _opens_column(statement: _Statement) -> bool:
    """True if a statement opens a COLUMN object, as pdsparser reads it.

    A trailing comment, as in ``OBJECT = COLUMN /* ... */``, is ignored.
    """
    return (statement.keyword == 'OBJECT'
            and statement.value.split('/*')[0].strip() == 'COLUMN')


#===============================================================================
def _name_of(statements: list[_Statement], index: int) -> str | None:
    """The NAME of the object opened by statement `index`, or None if it has none.

    The name is read as pdsparser reads it: without its quotes or a trailing comment.
    """
    names = [s.value for s in statements if s.owner == index and s.keyword == 'NAME']
    if len(names) != 1:
        return None
    value = names[0]
    if value.startswith('"'):
        end = value.find('"', 1)
        return value[1:end] if end > 0 else value
    return value.split('/*')[0].strip()


#===============================================================================
def _insert_anchor(statements: list[_Statement], owner: int | None, edit: LabelEdit, *,
                   where: str) -> _Statement:
    """The statement after which an inserted statement goes.

    Parameters:
        statements: All statements of the label.
        owner: The index of the scope's OBJECT statement, or None for the top level.
        edit: The insert edit.
        where: Description of the scope, for messages.

    Returns:
        The statement named by `edit.after`; else the last simple statement of the
        scope before its first nested object, which keeps the new statement with the
        scope's own keywords, ahead of a table's columns; else the scope's last simple
        statement.

    Raises:
        ValueError: If `edit.after` is not exactly once in the scope, or the scope has
            no simple statement to follow.
    """
    direct = [s for s in statements if s.owner == owner]
    simple = [s for s in direct if s.keyword not in _STRUCTURE_KEYWORDS]

    if edit.after is not None:
        found = [s for s in simple if s.keyword == edit.after]
        if len(found) != 1:
            raise ValueError(f'{edit.after} occurs {len(found)} times in {where}')
        return found[0]

    nested = [s.first for s in direct if s.keyword in _OPENERS]
    if len(nested) > 0:
        before = [s for s in simple if s.first < nested[0]]
        if len(before) > 0:
            return before[-1]
    if len(simple) == 0:
        raise ValueError(f'{where} has no statement to insert after')
    return simple[-1]


#===============================================================================
def _head(line: str, keyword: str) -> str:
    """The text before ``=`` for a statement aligned like `line`.

    Parameters:
        line: An existing statement line to align with.
        keyword: The keyword of the new statement.

    Returns:
        The indentation of `line`, then `keyword`, padded so that the ``=`` that follows
        falls in the same column as in `line` (or one space after a longer keyword).
    """
    indent = line[:len(line) - len(line.lstrip())]
    head = indent + keyword
    column = line.index('=')
    return head.ljust(column) if len(head) < column else head + ' '


#===============================================================================
def _statement_lines(model: str, keyword: str, value: str, *, eol: str) -> list[str]:
    """The lines of a new statement aligned like `model`.

    Parameters:
        model: An existing statement line to align with.
        keyword: The keyword.
        value: The value text; a line break in it (LF or CRLF) starts a continuation
            line.
        eol: The label's line terminator.

    Returns:
        The new statement's lines, each with the terminator.

    Raises:
        ValueError: If the value is not one complete value: if it is open (an unclosed
            quote or bracket) or is followed by another statement.
    """
    text = _head(model, keyword) + '= ' + value
    lines = [line + eol for line in text.replace('\r\n', '\n').split('\n')]
    try:
        found = _scan(lines)
    except ValueError as err:
        raise ValueError(f'the value of {keyword} is not complete: {value!r}') from err
    if len(found) != 1 or found[0].end != len(lines):
        raise ValueError(f'the value of {keyword} is not a single value: {value!r}')
    return lines


#===============================================================================
def _describe(edit: LabelEdit) -> str:
    """A description of an edit's scope, for messages."""
    if edit.column is not None:
        return f'COLUMN {edit.column}'
    return 'the table object' if edit.in_table else 'the top level'
