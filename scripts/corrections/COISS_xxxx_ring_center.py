#!/usr/bin/env python
################################################################################
# scripts/corrections/COISS_xxxx_ring_center.py - Pin the zero minimum ring radii.
################################################################################
"""Pin a minimum ring radius of 0 for the Cassini ISS images that contain the planet's center.

In COISS_1001 to COISS_2021, 36,929 rows give ``MINIMUM_RING_RADIUS`` = -0.001
(SETI/rms-data-projects#253 item 6). The column is the smallest radius at which a line of
sight in the frame meets the planet's equatorial (ring) plane in front of the camera,
whether or not the planet hides that point: computed so, it agrees with the index's
other rows (a median difference of 0.03% in COISS_2022 to COISS_2116, 0.06% in
COISS_2001 to COISS_2021, 0.4% in COISS_1xxx). The planet's center lies in that plane, so
where the frame contains the center, the minimum is 0, which the marker stands for.

For each -0.001 row of each volume, this script decides with rms-host-cassini whether
the frame contains the center of Saturn or, in COISS_1xxx, of Jupiter or Saturn: whether
the direction from the camera to the center at mid-exposure falls within the field of
view, in front of the camera. It writes the rows that do into a CSV file for
COISS_xxxx.py, with the new value 0 and an empty reason, which COISS_xxxx.py supplies, so
that the correction run needs no SPICE kernels. The rows that do not, and those with no
pointing, keep -0.001; with ``--others`` they are listed in a second CSV file, with the
minimum radius along the frame's edge where the frame meets the plane in front of the
camera.

Run this again only if the holdings or the kernels change.

Usage::

    python scripts/corrections/COISS_xxxx_ring_center.py METADATA OUT_CSV \\
        [--others CSV] [--jobs N]

where METADATA is the metadata directory holding COISS_1xxx and COISS_2xxx. It needs
rms-host-cassini and its SPICE kernels. A summary goes to standard error.
"""
import argparse
import csv
import multiprocessing
import sys
import warnings
from pathlib import Path
from typing import Any

import numpy as np
import oops
from host_cassini.oops import CassiniISS
from polymath import Pair

from metadata_tools.index_support.correct import FixedTable

MARKER = '-0.001'
COLUMN = 'MINIMUM_RING_RADIUS'
FIELDS = ['volume', 'key', 'column', 'old', 'new', 'reason']
OTHER_FIELDS = ['volume', 'key', 'target', 'status', 'planet', 'edge_minimum']


#===============================================================================
def main() -> None:
    """Write the CSV of the rows whose frame contains the planet's center."""
    parser = argparse.ArgumentParser(description=__doc__.partition('\n')[0])
    parser.add_argument('metadata', type=Path,
                        help='the metadata directory holding COISS_1xxx and COISS_2xxx')
    parser.add_argument('out_csv', type=Path, help='the CSV file to write')
    parser.add_argument('--others', type=Path,
                        help='a CSV file listing the -0.001 rows left as they are')
    parser.add_argument('--jobs', type=int, default=1, help='volumes run at once')
    args = parser.parse_args()

    labels = sorted(p for p in args.metadata.glob('COISS_[12]xxx/COISS_[12][0-9][0-9][0-9]/'
                                                  'COISS_[12][0-9][0-9][0-9]_index.lbl')
                    if not p.parent.name.endswith('999'))
    if len(labels) == 0:
        parser.error(f'no COISS volume indexes in {args.metadata}')
    with multiprocessing.get_context('spawn').Pool(args.jobs) as pool:
        results = pool.map(_volume, labels, chunksize=1)

    rows = [row for zeros, _ in results for row in zeros]
    others = [row for _, rest in results for row in rest]
    _write(args.out_csv, FIELDS, rows)
    print(f'{len(rows)} rows of 0 written to {args.out_csv}', file=sys.stderr)
    if args.others is not None:
        _write(args.others, OTHER_FIELDS, others)
    print(f'{len(others)} rows left at {MARKER}', file=sys.stderr)


#===============================================================================
def _volume(label: Path) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """The rows of one volume whose frame contains the center, and the others."""
    warnings.filterwarnings('ignore')
    CassiniISS.initialize()
    volume = label.parent.name
    table = FixedTable.read(label, key_columns=('FILE_NAME',))
    marked = {table.key(i)[0]: table.field(i, 'TARGET_NAME')[0]
              for i in range(len(table.rows)) if table.field(i, COLUMN)[0] == MARKER}
    zeros: list[dict[str, str]] = []
    others: list[dict[str, str]] = []
    if len(marked) == 0:
        return zeros, others
    planets = ('JUPITER', 'SATURN') if volume < 'COISS_2' else ('SATURN',)
    seen = set()
    observations: Any = CassiniISS.from_index(label, filter={'FILE_NAME': set(marked)})
    for obs in observations:
        key = obs.dict['FILE_NAME']
        seen.add(key)
        try:
            found = [(planet, *_frame_geometry(obs, planet)) for planet in planets]
        except Exception as e:  # SPICE gives no pointing
            others.append({'volume': volume, 'key': key, 'target': marked[key],
                           'status': f'no geometry: {str(e)[:60]}', 'planet': '',
                           'edge_minimum': ''})
            continue
        inside = [f for f in found if f[1]]
        if len(inside) > 0:
            zeros.append({'volume': volume, 'key': key, 'column': COLUMN, 'old': MARKER,
                          'new': '0', 'reason': ''})
        else:
            planet, _, edge = min(found, key=lambda f: np.inf if f[2] is None else f[2])
            others.append({'volume': volume, 'key': key, 'target': marked[key],
                           'status': 'center not in frame', 'planet': planet,
                           'edge_minimum': '' if edge is None else f'{edge:.3f}'})
    if seen != set(marked):
        raise ValueError(f'{volume}: rows not read: {sorted(set(marked) - seen)}')
    print(f'{volume}: {len(zeros)} of {len(marked)} contain the center', file=sys.stderr)
    return zeros, others


#===============================================================================
def _frame_geometry(obs: Any, planet: str) -> tuple[bool, float | None]:
    """Whether the frame contains the planet's center, and the edge's minimum radius.

    The minimum radius is that at which the frame's edge, sampled every pixel, meets
    the planet's ring plane in front of the camera; None where it nowhere does.
    """
    ring = oops.Body.lookup(planet + '_RING_PLANE')
    time = obs.midtime
    nu, nv = obs.fov.uv_shape.vals
    matrix = np.asarray(oops.Frame.as_frame(ring.frame).transform_at_time(time)
                        .matrix.vals)
    pos_j2000 = np.asarray(obs.path.event_at_time(time).wrt(planet, 'J2000').pos.vals)

    # The center: its direction from the camera, within the field of view and in front
    center = -pos_j2000 / np.linalg.norm(pos_j2000)
    ra = np.arctan2(center[1], center[0]) % (2 * np.pi)
    uv = obs.uv_from_ra_and_dec(ra, np.arcsin(center[2]), apparent=False).vals
    boresight = _directions(obs, np.array([[nu / 2, nv / 2]]))[0]
    inside = bool(0 <= uv[0] <= nu and 0 <= uv[1] <= nv and boresight @ center > 0)

    # The edge's minimum radius in the ring plane
    u = np.arange(0., nu + 0.5)
    v = np.arange(0., nv + 0.5)
    edge = np.concatenate([np.stack([u, np.zeros_like(u)], -1),
                           np.stack([u, np.full_like(u, nv)], -1),
                           np.stack([np.zeros_like(v), v], -1),
                           np.stack([np.full_like(v, nu), v], -1)])
    los = _directions(obs, edge) @ matrix.T
    pos = matrix @ pos_j2000
    t = -pos[2] / los[:, 2]
    points = pos[None, :] + t[:, None] * los
    radii = np.hypot(points[:, 0], points[:, 1])[t > 0]
    return inside, float(radii.min()) if radii.size > 0 else None


#===============================================================================
def _directions(obs: Any, uv: np.ndarray) -> np.ndarray:
    """Unit J2000 vectors of the lines of sight at the given (u, v) positions."""
    backplane = oops.Backplane(obs, oops.Meshgrid(obs.fov, Pair(uv)))
    ra = backplane.right_ascension(apparent=False).vals
    dec = backplane.declination(apparent=False).vals
    return np.stack([np.cos(dec) * np.cos(ra), np.cos(dec) * np.sin(ra), np.sin(dec)], -1)


#===============================================================================
def _write(path: Path, fields: list[str], rows: list[dict[str, str]]) -> None:
    """Write rows to a CSV file."""
    with path.open('w', encoding='utf-8', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=fields, lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)


if __name__ == '__main__':
    main()
