################################################################################
# tests/test_geometry_tables.py: table classes, Record.add, Suite helpers.
################################################################################
"""Tests for the geometry table classes, Record.add, and Suite helpers."""
import re
import types
from collections.abc import Callable, Iterator
from typing import Any, cast

import numpy as np
import oops
import pytest
from filecache import FCPath

import metadata_tools.common as com
import metadata_tools.defs as defs
from metadata_tools.config import get_geometry_config
from metadata_tools.geometry_support import prep, tables
from metadata_tools.geometry_support import suite as suite_mod
from metadata_tools.geometry_support.record import Record
from metadata_tools.geometry_support.suite import Suite

config = get_geometry_config()


class RecordingRecord:
    """A stand-in record whose .add records the dispatch arguments."""

    def __init__(self, **attrs: Any) -> None:
        """Store attributes and start an empty call log."""
        self.calls: list[tuple[Any, dict[str, Any]]] = []
        self.__dict__.update(attrs)

    def add(self, columns: Any, **kwargs: Any) -> list[str]:
        """Record the dispatch arguments and return a synthetic row."""
        self.calls.append((columns, kwargs))
        return [f'row:{kwargs}']


#===============================================================================
# Table.add dispatch
#===============================================================================
def test_inventory_table_add_formats_prefixes_and_list() -> None:
    """InventoryTable.add joins the prefixes and body list into one CSV row."""
    table = tables.InventoryTable()
    record = types.SimpleNamespace(prefixes=['"vol"', '"file"'],
                                   inventory=['IO', 'EUROPA'], pointing_available=True)
    table.add(record)  # type: ignore[arg-type]
    assert table.rows == ['"vol","file","IO,EUROPA"']


def test_inventory_table_lists_no_bodies_for_an_observation_without_pointing() -> None:
    """An observation without pointing still gets a row, with an empty body list."""
    table = tables.InventoryTable()
    record = types.SimpleNamespace(prefixes=['"vol"', '"file"'], inventory=[],
                                   pointing_available=False)
    table.add(record)  # type: ignore[arg-type]
    assert table.rows == ['"vol","file",""']


def _with_schema(table: Any, columns: Any = ('COLS',)) -> Any:
    """Attach a stub schema to a bare table, standing in for a resolved template."""
    table.schema = types.SimpleNamespace(columns=columns)
    return table


@pytest.mark.parametrize('pointing', [True, False])
def test_sky_table_add_uses_no_body(pointing: bool) -> None:
    """SkyTable.add hands its resolved columns over with no_body=True.

    Without pointing, the row is kept although every value in it is null.
    """
    table = _with_schema(tables.SkyTable(level='summary'))
    record = RecordingRecord(pointing_available=pointing)
    table.add(record)
    assert record.calls == [(('COLS',), {'no_body': True, 'allow_zero_rows': pointing})]


def test_sun_table_add_targets_sun() -> None:
    """SunTable.add dispatches with the fixed target SUN (body-style prefix)."""
    table = _with_schema(tables.SunTable(level='summary'))
    record = RecordingRecord()
    table.add(record)
    assert record.calls == [(('COLS',), {'target': 'SUN'})]


@pytest.mark.parametrize('pointing', [True, False])
def test_ring_table_add_only_when_rings_present(pointing: bool) -> None:
    """RingTable.add dispatches with the primary's name when rings are present.

    No grid is named: the ring plane is sampled across the whole field of view.
    Without pointing, the row is kept although every value in it is null.
    """
    table = _with_schema(tables.RingTable(level='summary'))
    record = RecordingRecord(primary='JUPITER', rings_present=True,
                             pointing_available=pointing)
    table.add(record)
    assert record.calls == [(('COLS',), {'name': 'JUPITER', 'allow_zero_rows': pointing})]


def test_ring_table_add_skips_without_rings() -> None:
    """RingTable.add skips records without rings."""
    table = _with_schema(tables.RingTable(level='summary'))
    record = RecordingRecord(primary='JUPITER', rings_present=False)
    table.add(record)
    assert record.calls == []


def test_ring_table_add_skips_without_primary() -> None:
    """RingTable.add skips records without a primary."""
    table = _with_schema(tables.RingTable(level='summary'))
    record = RecordingRecord(primary='', rings_present=True)
    table.add(record)
    assert record.calls == []


@pytest.mark.parametrize('pointing', [True, False])
def test_body_table_add_iterates_bodies(pointing: bool) -> None:
    """BodyTable.add dispatches once per body, each sampled on its own grid.

    Without pointing, each row is kept although every value in it is null.
    """
    table = _with_schema(tables.BodyTable(level='summary'))
    record = RecordingRecord(bodies=['IO', 'EUROPA'], pointing_available=pointing)
    table.add(record)
    assert record.calls == [
        (('COLS',), {'name': 'IO', 'target': 'IO', 'grid': 'IO',
                     'allow_zero_rows': pointing}),
        (('COLS',), {'name': 'EUROPA', 'target': 'EUROPA', 'grid': 'EUROPA',
                     'allow_zero_rows': pointing})]


#===============================================================================
# Record.add (drives prep_row + postprocess end to end)
#===============================================================================
class _Backplane:
    """A minimal Backplane stub returning fixed Scalars and empty masks."""
    shape = (4, 4)
    # masks.py reads backplane.meshgrid.shape (oops >= 0.3 interface).
    meshgrid = types.SimpleNamespace(shape=(4, 4))

    def evaluate(self, key: Any) -> Any:
        """Return a fixed two-value Scalar for any key."""
        return oops.Scalar(np.array([0.5, 1.0]), False)

    def where_in_back(self, target: str, obscurer: str) -> Any:
        """Return an all-False where-mask."""
        return types.SimpleNamespace(vals=np.zeros((4, 4), dtype=bool))

    where_inside_shadow = where_in_back

    def where_antisunward(self, target: str) -> Any:
        """Return an all-False where-mask."""
        return types.SimpleNamespace(vals=np.zeros((4, 4), dtype=bool))

    where_sunward = where_antisunward


def test_record_add_builds_summary_line(
        record_stub: Callable[..., Record], make_column: Callable[..., Any],
        monkeypatch: pytest.MonkeyPatch) -> None:
    """add() formats prefixes plus the evaluated backplane column."""
    monkeypatch.setattr(oops.Body, 'exists', staticmethod(lambda name: True))
    record = record_stub(
        pointing_available=True, sampling=8, blocker=None,
        primary='JUPITER', prefixes=['"vol"', '"file"'], backplane=_Backplane(),
        boxes={})
    columns = [make_column(key=('phase_angle', 'IO'), flag='DEG',
                           valid_minimum=0., valid_maximum=180.)]
    lines = record.add(columns, no_body=True)
    assert lines == ['"vol","file",  28.648,  57.296']


def test_record_add_binds_the_body_name(
        record_stub: Callable[..., Record], make_column: Callable[..., Any],
        monkeypatch: pytest.MonkeyPatch) -> None:
    """A name binds the BODYX placeholder before the backplane is evaluated."""
    monkeypatch.setattr(oops.Body, 'exists', staticmethod(lambda name: True))
    seen: list[Any] = []

    class _Recording(_Backplane):
        """A backplane that records the keys it is asked to evaluate."""

        def evaluate(self, key: Any) -> Any:
            """Record the key, then defer to the fixed stub value."""
            seen.append(key)
            return super().evaluate(key)

    record = record_stub(
        pointing_available=True, sampling=8, blocker=None,
        primary='JUPITER', prefixes=['"vol"', '"file"'], backplane=_Recording(),
        boxes={})
    columns = [make_column(key=('phase_angle', defs.BODYX), flag='DEG',
                           valid_minimum=0., valid_maximum=180.)]
    lines = record.add(columns, name='JUPITER', no_body=True)
    assert seen == [('phase_angle', 'JUPITER')]
    assert lines == ['"vol","file",  28.648,  57.296']


def test_record_add_samples_the_named_grid(
        record_stub: Callable[..., Record], make_column: Callable[..., Any],
        monkeypatch: pytest.MonkeyPatch) -> None:
    """A grid names the body whose backplane, and sampling, the row is built on."""
    monkeypatch.setattr(oops.Body, 'exists', staticmethod(lambda name: True))
    record = record_stub(
        pointing_available=True, sampling=8, blocker=None,
        primary='JUPITER', prefixes=['"vol"', '"file"'], backplane=None,
        boxes={'IO': 'BOX'},
        _backplanes={('IO', 0.1): (_Backplane(), 3), ('IO', 1.5): (_Backplane(), 5)})
    seen: list[Any] = []
    real = prep.prep_row

    def _prep_row(*args: Any, **kwargs: Any) -> Any:
        seen.append((args[2], kwargs['sampling'], kwargs['grids']))
        return real(*args, **kwargs)

    monkeypatch.setattr(prep, 'prep_row', _prep_row)
    columns = [make_column(key=('phase_angle', 'IO'), flag='DEG',
                           valid_minimum=0., valid_maximum=180.),
               make_column(key=('limb_altitude', 'IO'), margin=1.5, flag='DEG',
                           valid_minimum=0., valid_maximum=180.)]
    lines = record.add(columns, grid='IO', no_body=True)
    assert lines == ['"vol","file",  28.648,  57.296,  28.648,  57.296']
    # The row's own backplane, plus one for the margin that a column declares.
    assert seen == [(record._backplanes[('IO', 0.1)][0], 3,
                     {1.5: record._backplanes[('IO', 1.5)]})]


#===============================================================================
# Suite static / light helpers
#===============================================================================
def test_suite_add_tables_creates_four_tables() -> None:
    """add_tables registers the inventory, sky, ring, and body tables."""
    suite = Suite.__new__(Suite)
    suite.template_path = None  # type: ignore[assignment]
    suite.volume_id = 'GO_0001'
    suite.tables = []
    suite.add_tables(None)  # type: ignore[arg-type]
    qualifiers = [t.qualifier for t in suite.tables]
    # No 'sun': the sun table is not wired in (see tables.SunTable).
    assert qualifiers == ['inventory', 'sky', 'ring', 'body']


def test_suite_add_tables_names_summary_files(tmp_path: Any) -> None:
    """The suite's geometry tables carry level='summary', so they name real files.

    The level feeds both the output file name and the label template name, so a
    missing level yields <volume>_<kind>_None.tab and a template that does not
    exist -- invisible until a write is attempted.
    """
    suite = Suite.__new__(Suite)
    suite.template_path = None  # type: ignore[assignment]
    suite.volume_id = 'GO_0001'
    suite.tables = []
    suite.add_tables(tmp_path)

    by_qualifier = {t.qualifier: t for t in suite.tables}
    for qualifier in ('sky', 'ring', 'body'):
        assert by_qualifier[qualifier].level == 'summary'
        assert by_qualifier[qualifier].filename.name == f'GO_0001_{qualifier}_summary.tab'
    # The inventory table is level-free and names a .csv.
    assert by_qualifier['inventory'].level is None
    assert by_qualifier['inventory'].filename.name == 'GO_0001_inventory.csv'


def test_suite_make_record_builds_one_record(monkeypatch: pytest.MonkeyPatch) -> None:
    """make_record builds a single Record from the observation it is given."""
    suite = Suite.__new__(Suite)
    suite.volume_id = 'GO_0001'
    suite.meshgrids = {}
    suite.sampling = 8
    suite.body_samples = 16
    suite.filespec_width = 32
    created: list[Any] = []
    monkeypatch.setattr(
        suite_mod, 'Record',
        lambda *args: created.append(args) or 'RECORD')  # type: ignore[func-returns-value]
    record = suite.make_record('obs0')
    assert record == 'RECORD'  # type: ignore[comparison-overlap]
    assert created == [('obs0', 'GO_0001', {}, 8, 16, 32)]


def _table_with_filespec(width: int) -> Any:
    """Return a table stand-in whose schema declares a file-specification width."""
    stub = types.SimpleNamespace(name='FILE_SPECIFICATION_NAME', width=width)
    other = types.SimpleNamespace(name='VOLUME_ID', width=9)
    return types.SimpleNamespace(schema=types.SimpleNamespace(prefix_stubs=(other, stub)))


def test_suite_filespec_width_comes_from_the_templates() -> None:
    """The width is the templates' FILE_SPECIFICATION_NAME width, less the quotes."""
    suite = Suite.__new__(Suite)
    # The inventory table has no schema; a bare table has schema None.
    suite.tables = cast(Any, [types.SimpleNamespace(), types.SimpleNamespace(schema=None),
                              _table_with_filespec(46), _table_with_filespec(46)])
    assert suite._filespec_width() == 44


def test_suite_filespec_width_rejects_templates_that_disagree(tmp_path: Any) -> None:
    """Tables that share a row prefix must declare one width for it."""
    suite = Suite.__new__(Suite)
    suite.template_path = FCPath(tmp_path / 'templates' / 'X_supplemental_index.lbl')
    suite.tables = [_table_with_filespec(34), _table_with_filespec(46)]
    with pytest.raises(RuntimeError, match=re.escape(
            'must declare one width for FILE_SPECIFICATION_NAME, but declare [32, 44]')):
        suite._filespec_width()
    suite.tables = []
    with pytest.raises(RuntimeError, match='but declare none'):
        suite._filespec_width()


def test_suite_add_dispatches_to_every_table() -> None:
    """add() hands the record to every table in the suite."""
    suite = Suite.__new__(Suite)
    sky: Any = types.SimpleNamespace(added=[], add=lambda r: sky.added.append(r))
    inv: Any = types.SimpleNamespace(added=[], add=lambda r: inv.added.append(r))
    suite.tables = [sky, inv]
    rec = types.SimpleNamespace()
    suite.add(rec)  # type: ignore[arg-type]
    assert sky.added == [rec]
    assert inv.added == [rec]


def test_suite_write_calls_each_table(monkeypatch: pytest.MonkeyPatch) -> None:
    """write() forwards labels_only to every table."""
    suite = Suite.__new__(Suite)
    written: list[bool] = []
    suite.tables = [
        types.SimpleNamespace(  # type: ignore[list-item]
            write=lambda labels_only: written.append(labels_only))]
    suite.write(labels_only=True)
    assert written == [True]


def test_suite_create_processes_observations(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """create() makes, adds, and writes records for a matching observation."""
    suite = Suite.__new__(Suite)
    suite.observations = iter([types.SimpleNamespace(basename='C0123.IMG',
                                                     filepath='data/C0123.IMG')])
    suite.glob = 'C0*'
    suite.first = None
    suite.nrows = None
    suite.volume_id = 'GO_0001'
    added: list[Any] = []
    written: list[Any] = []
    monkeypatch.setattr(Suite, 'make_record', lambda self, observation: 'rec')
    monkeypatch.setattr(Suite, 'add', lambda self, record: added.append(record))
    monkeypatch.setattr(Suite, 'write',
                        lambda self, labels_only=False: written.append(labels_only))
    monkeypatch.setattr(config, 'cleanup', lambda: None, raising=False)
    monkeypatch.setattr(com, 'get_logger',
                        lambda: types.SimpleNamespace(
                            info=lambda *a, **k: None, warning=lambda *a, **k: None,
                            close=lambda: None))
    suite.create()
    assert added == ['rec']
    assert written == [False]


def test_suite_create_matches_a_data_file_to_the_label_glob(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """An index that names data files is matched against a glob of labels."""
    suite = Suite.__new__(Suite)
    suite.observations = iter([
        types.SimpleNamespace(basename='N1454725799_1.IMG',
                              filepath='data/1454725799_1455008789/N1454725799_1.IMG'),
        types.SimpleNamespace(basename='X1454725799_1.IMG',
                              filepath='data/1454725799_1455008789/X1454725799_1.IMG')])
    suite.glob = '[NW]*.LBL'
    suite.first = None
    suite.nrows = None
    suite.volume_id = 'COISS_2001'
    added: list[Any] = []
    warnings: list[str] = []
    monkeypatch.setattr(Suite, 'make_record', lambda self, observation: observation.basename)
    monkeypatch.setattr(Suite, 'add', lambda self, record: added.append(record))
    monkeypatch.setattr(Suite, 'write', lambda self, labels_only=False: None)
    monkeypatch.setattr(config, 'cleanup', lambda: None, raising=False)
    monkeypatch.setattr(com, 'get_logger',
                        lambda: types.SimpleNamespace(
                            info=lambda *a, **k: None,
                            warning=lambda msg, *a: warnings.append(msg % a),
                            close=lambda: None))
    suite.create()
    assert added == ['N1454725799_1.IMG']
    assert warnings == ['Skipping X1454725799_1.IMG; glob mismatch.']


def test_suite_create_skips_glob_mismatch(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """Observations not matching the glob are skipped entirely."""
    suite = Suite.__new__(Suite)
    suite.observations = iter([types.SimpleNamespace(basename='OTHER.IMG',
                                                     filepath='data/OTHER.IMG')])
    suite.glob = 'C0*'
    suite.first = None
    suite.nrows = None
    suite.volume_id = 'GO_0001'
    added: list[Any] = []
    warnings: list[str] = []
    monkeypatch.setattr(Suite, 'make_record', lambda self, observation: 'rec')
    monkeypatch.setattr(Suite, 'add', lambda self, record: added.append(record))
    monkeypatch.setattr(Suite, 'write', lambda self, labels_only=False: None)
    monkeypatch.setattr(config, 'cleanup', lambda: None, raising=False)
    monkeypatch.setattr(com, 'get_logger',
                        lambda: types.SimpleNamespace(
                            info=lambda *a, **k: None,
                            warning=lambda msg, *a: warnings.append(msg % a),
                            close=lambda: None))
    suite.create()
    # The lone observation does not match the glob -> nothing added, skip logged.
    assert added == []
    assert warnings == ['Skipping OTHER.IMG; glob mismatch.']


def test_suite_create_skips_pattern_mismatch(monkeypatch: pytest.MonkeyPatch) -> None:
    """Observations outside the --pattern selection are skipped with a warning."""
    suite = Suite.__new__(Suite)
    suite.observations = iter([types.SimpleNamespace(basename='C0123.IMG',
                                                     filepath='data/C0123.IMG')])
    suite.glob = 'C0*'
    suite.first = None
    suite.nrows = None
    suite.volume_id = 'GO_0001'
    added: list[Any] = []
    warnings: list[str] = []
    monkeypatch.setattr(Suite, 'make_record', lambda self, observation: 'rec')
    monkeypatch.setattr(Suite, 'add', lambda self, record: added.append(record))
    monkeypatch.setattr(Suite, 'write', lambda self, labels_only=False: None)
    monkeypatch.setattr(config, 'cleanup', lambda: None, raising=False)
    monkeypatch.setattr(com, 'get_logger',
                        lambda: types.SimpleNamespace(
                            info=lambda *a, **k: None,
                            warning=lambda msg, *a: warnings.append(msg % a),
                            close=lambda: None))
    suite.create(pattern='*/C9*')
    assert added == []
    assert warnings == ['Skipping C0123.IMG; pattern mismatch.']


def test_suite_create_stops_at_first(monkeypatch: pytest.MonkeyPatch) -> None:
    """With first=N, create() stops after N records and examines no further files."""
    suite = Suite.__new__(Suite)
    suite.observations = iter([types.SimpleNamespace(basename=name, filepath='data/' + name)
                               for name in ('C01.IMG', 'C02.IMG', 'OTHER.IMG')])
    suite.glob = 'C0*'
    suite.first = 1
    suite.nrows = None
    suite.volume_id = 'GO_0001'
    added: list[Any] = []
    warnings: list[Any] = []
    monkeypatch.setattr(Suite, 'make_record', lambda self, observation: observation.basename)
    monkeypatch.setattr(Suite, 'add', lambda self, record: added.append(record))
    monkeypatch.setattr(Suite, 'write', lambda self, labels_only=False: None)
    monkeypatch.setattr(config, 'cleanup', lambda: None, raising=False)
    monkeypatch.setattr(com, 'get_logger',
                        lambda: types.SimpleNamespace(
                            info=lambda *a, **k: None,
                            warning=lambda *a, **k: warnings.append(a),
                            close=lambda: None))
    suite.create()
    assert added == ['C01.IMG']
    # The loop ended before reaching OTHER.IMG, so no glob-mismatch warning.
    assert warnings == []


def test_suite_create_reads_the_rows_as_it_goes(monkeypatch: pytest.MonkeyPatch) -> None:
    """create() consumes a one-pass iterator, reading no row past the last it needs."""
    read: list[str] = []

    def rows() -> Iterator[Any]:
        for name in ('C01.IMG', 'C02.IMG', 'C03.IMG'):
            read.append(name)
            yield types.SimpleNamespace(basename=name, filepath='data/' + name)

    suite = Suite.__new__(Suite)
    suite.observations = rows()
    suite.glob = 'C0*'
    suite.first = 2
    suite.nrows = 3
    suite.volume_id = 'GO_0001'
    added: list[Any] = []
    progress: list[str] = []
    monkeypatch.setattr(Suite, 'make_record', lambda self, observation: observation.basename)
    monkeypatch.setattr(Suite, 'add', lambda self, record: added.append(record))
    monkeypatch.setattr(Suite, 'write', lambda self, labels_only=False: None)
    monkeypatch.setattr(config, 'cleanup', lambda: None, raising=False)
    monkeypatch.setattr(com, 'get_logger',
                        lambda: types.SimpleNamespace(
                            info=lambda msg, *a: progress.append(msg % a),
                            warning=lambda *a, **k: None, close=lambda: None))
    suite.create()
    assert added == ['C01.IMG', 'C02.IMG']
    # The third row is read only to find that the first two were enough
    assert read == ['C01.IMG', 'C02.IMG', 'C03.IMG']
    assert progress == ['GO_0001  C01.IMG    1/   3', 'GO_0001  C02.IMG    2/   3']


def test_index_row_count_reads_rows_from_the_label(tmp_path: Any) -> None:
    """The row count comes from the ROWS of the label beside the index."""
    (tmp_path / 'GO_0001_index.lbl').write_text(
        'PDS_VERSION_ID = PDS3\r\n'
        'OBJECT = INDEX_TABLE\r\n'
        '  ROWS = 481\r\n'
        'END_OBJECT = INDEX_TABLE\r\n'
        'END\r\n')
    assert suite_mod._index_row_count(FCPath(tmp_path / 'GO_0001_index.tab')) == 481
    assert suite_mod._index_row_count(FCPath(tmp_path / 'GO_0001_index.lbl')) == 481


def test_index_row_count_is_none_without_rows(tmp_path: Any) -> None:
    """A missing label, or one that gives no ROWS, leaves the total out."""
    assert suite_mod._index_row_count(FCPath(tmp_path / 'missing_index.lbl')) is None
    (tmp_path / 'GO_0001_index.lbl').write_text('PDS_VERSION_ID = PDS3\r\nEND\r\n')
    assert suite_mod._index_row_count(FCPath(tmp_path / 'GO_0001_index.lbl')) is None
