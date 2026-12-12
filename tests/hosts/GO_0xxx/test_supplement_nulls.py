################################################################################
# tests/hosts/GO_0xxx/test_supplement_nulls.py: GOSSI supplement null constants
################################################################################
"""The GO supplement's null constants are never real values (rms-data-projects#258 item 2).

The template is read as the index code reads it, so these tests need no holdings.
"""
from pathlib import Path
from typing import Any

import pytest
from filecache import FCPath
from pdstemplate.pds3table import Pds3Table

import metadata_tools.index_support as idx
import metadata_tools.util as util
from metadata_tools.column_grammar import strip_comments
from metadata_tools.config import get_index_config
from metadata_tools.hosts.GO_0xxx import index_config

TEMPLATE = (Path(__file__).parents[3] / 'src' / 'metadata_tools' / 'hosts' / 'GO_0xxx' /
            'templates' / 'GO_0xxx_supplemental_index.lbl')
LABEL_PATH = FCPath('/x/GO_0017/C3/JUPITER/C0368369268R.LBL')   # not read


#===============================================================================
def _stubs() -> dict[str, dict[str, Any]]:
    """The template's column stubs by NAME."""
    template = strip_comments(FCPath(TEMPLATE),
                              str(util.read_txt_file(FCPath(TEMPLATE), as_string=True)))
    table = Pds3Table('/x/GO_0017_supplemental_index.lbl', template, validate=False,
                      numbers=True, formats=True)
    return {stub['NAME']: stub for stub in idx.IndexTable._get_column_values(table)}


#===============================================================================
def _value(name: str, label_dict: dict[str, Any]) -> Any:
    """The value the index code writes in column `name` for a label."""
    table = idx.IndexTable.__new__(idx.IndexTable)
    table.usage = {}
    return table._index_one_value(_stubs()[name], LABEL_PATH, label_dict)


#===============================================================================
@pytest.mark.parametrize(('label_dict', 'expected'), [
    ({'IMAGE_TIME': '1996-12-19T14:56:44.633Z', 'ON_CHIP_MOSAIC_FLAG': 'N'}, 'N'),
    ({'IMAGE_TIME': '1996-12-19T14:56:44.633Z', 'ON_CHIP_MOSAIC_FLAG': 'Y'}, 'Y'),
    ({'IMAGE_TIME': '1990-02-10T05:12:17.082Z'}, 'UNK'),
    ({'IMAGE_TIME': '1994-07-19T09:47:38.334Z'}, 'Y'),       # SL9, no keyword
])
def test_on_chip_mosaic_flag(label_dict: dict[str, Any], expected: str,
                             monkeypatch: pytest.MonkeyPatch) -> None:
    """'N' is a real flag; a label without one gives UNK, but for the SL9 mosaics."""
    # The test session's host config is a stand-in; use GO's own key function.
    monkeypatch.setattr(get_index_config(), 'key__on_chip_mosaic_flag',
                        index_config.key__on_chip_mosaic_flag, raising=False)
    assert _value('ON_CHIP_MOSAIC_FLAG', label_dict) == expected
    assert _stubs()['ON_CHIP_MOSAIC_FLAG']['NULL_CONSTANT'] == 'UNK'


#===============================================================================
@pytest.mark.parametrize(('label_dict', 'expected'), [
    ({'PRODUCT_VERSION_ID': 0}, 0),
    ({'PRODUCT_VERSION_ID': 2}, 2),
    ({}, -1),
])
def test_product_version_id(label_dict: dict[str, Any], expected: int) -> None:
    """Version 0 is real; a label without a version gives -1."""
    assert _value('PRODUCT_VERSION_ID', label_dict) == expected
    assert _stubs()['PRODUCT_VERSION_ID']['NULL_CONSTANT'] == -1
    assert idx.IndexTable._format_column(_stubs()['PRODUCT_VERSION_ID'], -1) == '-1'
