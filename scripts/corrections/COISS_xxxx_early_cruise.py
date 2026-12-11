#!/usr/bin/env python
################################################################################
# scripts/corrections/COISS_xxxx_early_cruise.py - Pin the early cruise start values.
################################################################################
"""Pin the start counts and start times of the Cassini ISS early cruise images.

The first 1,250 images of COISS_1001 (``W1294561143_1``, 1999-01-09, through
``N1343357427_1``, 2000-07-27) give a start count that is the stop count less the
exposure in milliseconds counted as seconds (SETI/rms-data-projects#253 item 2), and the
427 of them whose shutter was enabled and whose exposure is not zero give the time of the
shutter's close as their ``START_TIME`` (item 3). For each of these 427 rows, this script
writes the right values into a CSV file for COISS_xxxx.py, so that the correction run
needs no SPICE kernels:

- ``SPACECRAFT_CLOCK_START_COUNT``: the count that the Cassini spacecraft clock kernel
  gives for the time ``EXPOSURE_DURATION`` milliseconds before the stop count, computed
  by rms-host-cassini as it computes these counts for itself. The stop count, the image
  number with zero ticks, is right.
- ``START_TIME``: ``IMAGE_TIME`` less ``EXPOSURE_DURATION``, as the index label defines
  it. Each must agree, within the 1 ms to which the times are rounded, with
  ``IMAGE_MID_TIME`` less the same half exposure, which these rows already give, or the
  script stops.

The shutter-disabled early cruise images are corrected by COISS_xxxx.py itself (item 9),
and need no kernel. Run this again only if the holdings or the clock kernel change.

Usage::

    python scripts/corrections/COISS_xxxx_early_cruise.py METADATA OUT_CSV

where METADATA is the metadata directory holding COISS_1xxx. It needs rms-host-cassini
and its SPICE kernels. A summary goes to standard error.
"""
import argparse
import csv
import datetime as dt
import sys
from pathlib import Path

from host_cassini.oops import CassiniISS
from host_cassini.oops._cassini import _sclk_from_tdb, _tdb_from_sclk

from metadata_tools.index_support.correct import FixedTable

VOLUME = 'COISS_1001'
LAST_EARLY_CRUISE_IMAGE = 1343357427
TIME_FORMAT = '%Y-%jT%H:%M:%S.%f'
REASON_COUNT = ('253-2: start count one exposure before the stop count, from the '
                'Cassini spacecraft clock kernel')
REASON_TIME = '253-3: START_TIME is IMAGE_TIME less the exposure'


#===============================================================================
def main() -> None:
    """Write the CSV of early cruise start counts and times."""
    parser = argparse.ArgumentParser(description=__doc__.partition('\n')[0])
    parser.add_argument('metadata', type=Path,
                        help='the metadata directory holding COISS_1xxx')
    parser.add_argument('out_csv', type=Path, help='the CSV file to write')
    args = parser.parse_args()
    CassiniISS.initialize()

    table = FixedTable.read(args.metadata / 'COISS_1xxx' / VOLUME / f'{VOLUME}_index.lbl',
                            key_columns=('FILE_NAME',))
    rows = []
    for i in range(len(table.rows)):
        def field(column: str, i: int = i) -> str:
            return table.field(i, column)[0]

        exposure = float(field('EXPOSURE_DURATION'))
        if (int(field('IMAGE_NUMBER')) > LAST_EARLY_CRUISE_IMAGE
                or field('SHUTTER_STATE_ID') != 'ENABLED' or exposure == 0.):
            continue
        key = field('FILE_NAME')
        stop = field('SPACECRAFT_CLOCK_STOP_COUNT')
        if stop != field('IMAGE_NUMBER') + '.000':
            raise ValueError(f'{key}: stop count {stop} is not the image number')
        start_count = _sclk_from_tdb(_tdb_from_sclk(stop) - exposure / 1000.)

        image_time = _parse(field('IMAGE_TIME'))
        start = image_time - dt.timedelta(milliseconds=exposure)
        mid = _parse(field('IMAGE_MID_TIME'))
        mid_start = mid - (image_time - mid)
        if abs((start - mid_start).total_seconds()) > 0.0011:
            raise ValueError(f'{key}: IMAGE_TIME less the exposure is {_format(start)}, '
                             f'but IMAGE_MID_TIME gives {_format(mid_start)}')
        start_time = _format(start)

        rows.append({'volume': VOLUME, 'key': key, 'column': 'SPACECRAFT_CLOCK_START_COUNT',
                     'old': field('SPACECRAFT_CLOCK_START_COUNT'), 'new': start_count,
                     'reason': REASON_COUNT})
        rows.append({'volume': VOLUME, 'key': key, 'column': 'START_TIME',
                     'old': field('START_TIME'), 'new': start_time, 'reason': REASON_TIME})

    with args.out_csv.open('w', encoding='utf-8', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=['volume', 'key', 'column', 'old', 'new',
                                               'reason'], lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
    print(f'{len(rows) // 2} rows written to {args.out_csv}', file=sys.stderr)


#===============================================================================
def _parse(text: str) -> dt.datetime:
    """A time of the table, such as 1999-009T08:14:21.687, as a datetime.

    The early cruise falls between the leap seconds of 1998 and 2005, so UTC times can
    be subtracted as they are.
    """
    return dt.datetime.strptime(text, TIME_FORMAT)


#===============================================================================
def _format(time: dt.datetime) -> str:
    """A time in the table's form, to the millisecond."""
    millis = round(time.microsecond / 1000.)
    time = time.replace(microsecond=0) + dt.timedelta(milliseconds=millis)
    return time.strftime('%Y-%jT%H:%M:%S.') + f'{time.microsecond // 1000:03d}'


if __name__ == '__main__':
    main()
