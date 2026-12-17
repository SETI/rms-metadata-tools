#!/usr/bin/env python
################################################################################
# scripts/corrections/VGISS_xxxx_pinned.py - Pin the Voyager ISS values from outside.
################################################################################
"""Pin the Voyager ISS index values that come from the VICAR headers and the clock kernel.

Writes two CSV files for VGISS_xxxx.py, so that the correction run reads no image file
and needs no SPICE kernel (SETI/rms-data-projects#260, as answered on the issue):

- ``VGISS_xxxx_index_values.csv``, for the raw image indexes, whose
  ``EXPOSURE_DURATION`` is read nine bytes wide, as corrected by item 1:

  - ``EXPOSURE_DURATION`` of each image in ``VGISS_xxxx_exposure_images.txt`` (item 4,
    and ``C3940530`` of item 2), from its VICAR header, where the index differs. The
    header's ``LAB03`` line gives it in milliseconds.
  - ``IMAGE_TIME`` of the 16 dark frames that give none (item 2): the time of the clock
    stop count, from the Voyager clock kernel by rms-host-voyager, to the second, as
    the index writes every time (``STOP_TIME`` cut to the second).

- ``VGISS_xxxx_supplement_values.csv``, for the supplemental indexes: the same 16 rows'
  ``STOP_TIME``, the time of the clock count to 1/100 s, and ``START_TIME``, one
  exposure earlier.

``C4070710``, the 17th row without a time, is left without one: it is the wide angle
frame of a simultaneous exposure whose count follows the shutter by one of several
delays, and its partner frame is not in the archive.

Usage::

    python scripts/corrections/VGISS_xxxx_pinned.py METADATA OUT_DIR [--volumes URL]

where METADATA is the metadata directory holding VGISS_5xxx to VGISS_8xxx, and URL is
the root of the volumes tree (default ``https://pds-rings.seti.org/holdings/volumes``).
It needs rms-host-voyager and its SPICE kernels.
"""
import argparse
import csv
import re
import sys
import urllib.request
from pathlib import Path

import cspyce
import julian
from host_voyager.oops import VoyagerISS
from host_voyager.oops._voyager import _Voyager

from metadata_tools.index_support.correct import FixedTable, LabelEdit

KEY = ('FILE_SPECIFICATION_NAME',)
# Item 1: the labels declare EXPOSURE_DURATION two bytes too narrow; it is read whole.
WIDTH_EDIT = LabelEdit('BYTES', 'set', value='9', column='EXPOSURE_DURATION')
IMAGES = Path(__file__).with_name('VGISS_xxxx_exposure_images.txt')
INDEX_CSV = 'VGISS_xxxx_index_values.csv'
SUPPLEMENT_CSV = 'VGISS_xxxx_supplement_values.csv'
NO_TIME = 'C4070710'
HEADER_BYTES = 4096
EXPOSURE = re.compile(r"LAB03='[^']*?EXP\s+([0-9.]+)\s+MSEC")
FIELDS = ['volume', 'key', 'column', 'old', 'new', 'reason']

REASON_EXPOSURE = '260-4: the exposure the VICAR header gives'
REASON_FILL = '260-2: the exposure the VICAR header gives; the label gives none'
REASON_TIME = '260-2: the time of the clock stop count, from the Voyager clock kernel'
REASON_START = '260-2: one exposure before the time of the clock stop count'


#===============================================================================
def main() -> None:
    """Write the two CSV files."""
    parser = argparse.ArgumentParser(description=__doc__.partition('\n')[0])
    parser.add_argument('metadata', type=Path,
                        help='the metadata directory holding VGISS_5xxx to VGISS_8xxx')
    parser.add_argument('out_dir', type=Path, help='where to write the CSV files')
    parser.add_argument('--volumes', default='https://pds-rings.seti.org/holdings/volumes',
                        help='the root of the volumes tree')
    args = parser.parse_args()

    images = {line.strip() for line in IMAGES.read_text(encoding='utf-8').splitlines()
              if line.strip() and not line.startswith('#')}
    index_rows: list[dict[str, str]] = []
    supplement_rows: list[dict[str, str]] = []
    found = set()
    VoyagerISS.initialize()

    for label in sorted(args.metadata.glob('VGISS_[5-8]xxx/VGISS_[5-8][0-9][0-9][0-9]/'
                                           '*_raw_image_index.lbl')):
        volume = label.parent.name
        if volume.endswith('999'):
            continue
        index = FixedTable.read(label, key_columns=KEY)
        index.edit_label([WIDTH_EDIT])
        supplement = FixedTable.read(label.with_name(f'{volume}_supplemental_index.lbl'),
                                     key_columns=KEY)
        positions = supplement.key_map()
        for i in range(len(index.rows)):
            spec = index.key(i)[0]
            image = Path(spec).name[:8]
            exposure = index.field(i, 'EXPOSURE_DURATION')[0]
            if image in images:
                found.add(image)
                url = (f'{args.volumes}/{label.parent.parent.name}/{volume}/'
                       f'{spec.removesuffix(".LBL")}.IMG')
                new = f'{_header_exposure(url) / 1000.:.4f}'
                if new != exposure:
                    reason = REASON_FILL if float(exposure) < -99. else REASON_EXPOSURE
                    index_rows.append(_row(volume, spec, 'EXPOSURE_DURATION', exposure, new,
                                           reason))
                    exposure = new
            if index.field(i, 'IMAGE_TIME')[0] != 'UNK' or image == NO_TIME:
                continue
            if image not in {'C2783018', 'C2783021', 'C2929725', 'C3214656', 'C3214657',
                             'C3214709', 'C3214710', 'C3215613', 'C3215623', 'C3833325',
                             'C3833330', 'C3940251', 'C3940254', 'C3940530', 'C3940532',
                             'C3940533'}:
                print(f'{volume} {spec}: no IMAGE_TIME, but not one of the 16 of item 2; '
                      'left as it is', file=sys.stderr)
                continue
            j = positions[(spec,)]
            vgr = int(index.field(i, 'INSTRUMENT_HOST_NAME')[0][-1])
            stop = _count_time(vgr, supplement.field(j, 'SPACECRAFT_CLOCK_STOP_COUNT')[0])
            start = stop - float(exposure)
            stop_text = julian.iso_from_tai(stop, digits=2)
            index_rows.append(_row(volume, spec, 'IMAGE_TIME', 'UNK', stop_text[:19],
                                   REASON_TIME))
            supplement_rows.append(_row(volume, spec, 'STOP_TIME',
                                        supplement.field(j, 'STOP_TIME')[0], stop_text,
                                        REASON_TIME))
            supplement_rows.append(_row(volume, spec, 'START_TIME',
                                        supplement.field(j, 'START_TIME')[0],
                                        julian.iso_from_tai(start, digits=2), REASON_START))
        print(f'{volume}: {len(index.rows)} rows', file=sys.stderr)

    missing = sorted(images - found)
    if len(missing) > 0:
        raise ValueError(f'not in any raw image index: {missing}')
    for name, rows in ((INDEX_CSV, index_rows), (SUPPLEMENT_CSV, supplement_rows)):
        with (args.out_dir / name).open('w', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=FIELDS, lineterminator='\n')
            writer.writeheader()
            writer.writerows(rows)
        print(f'{name}: {len(rows)} values', file=sys.stderr)


#===============================================================================
def _header_exposure(url: str) -> float:
    """The exposure in milliseconds that an image's VICAR header gives."""
    request = urllib.request.Request(url, headers={'Range': f'bytes=0-{HEADER_BYTES - 1}',
                                                   'User-Agent': 'rms-metadata-tools'})
    with urllib.request.urlopen(request, timeout=60) as response:
        text = response.read().decode('latin-1')
    match = EXPOSURE.search(text)
    if match is None:
        raise ValueError(f'{url}: the header gives no exposure')
    return float(match.group(1))


#===============================================================================
def _count_time(vgr: int, count: str) -> float:
    """The time (TAI) of a Voyager FDS clock count, such as 27830:18:001."""
    ticks = _Voyager.sclk_ticks(vgr, count)  # type: ignore[no-untyped-call]
    if ticks is None:
        raise ValueError(f'Voyager {vgr} count {count} is in no single clock partition')
    return float(julian.tai_from_tdb(cspyce.sct2e(_Voyager.SPACECRAFT_IDS[vgr], ticks)))


#===============================================================================
def _row(volume: str, key: str, column: str, old: str, new: str,
         reason: str) -> dict[str, str]:
    """One CSV row."""
    return {'volume': volume, 'key': key, 'column': column, 'old': old, 'new': new,
            'reason': reason}


if __name__ == '__main__':
    main()
