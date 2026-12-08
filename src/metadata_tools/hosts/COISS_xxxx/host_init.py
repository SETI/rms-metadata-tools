"""Initialize the Cassini ISS host module.

Importing this module for its side effects initializes the ``rms-host-cassini``
ISS host. It is imported by this host's ``geometry_config`` module, which the
config registry loads lazily on the first ``get_geometry_config()`` call. The body
registry (``metadata_tools.bodies``) is built lazily on its own first call and
needs no import here.
"""
import cspyce
import spicedb
from filecache import FCPath
from host_cassini.oops import CassiniISS

CassiniISS.initialize()


#===============================================================================
# TEMPORARY WORKAROUND: remove once SETI/rms-host-cassini#42 is released.
#
# The host loads its C kernels from the SPICE database, which lists none of the
# cruise C kernels in Cassini/CK-cruise/; without them, about 6,300 COISS_1xxx
# images have no pointing and are dropped from the geometry tables. Furnish them
# here instead. They go in after the gapfill C kernels that initialize() loads,
# so they take precedence over those, and before the reconstructed C kernels,
# which the host furnishes lazily as observations need them and which therefore
# take precedence over these where both cover a time.
#
# To remove: once a release of rms-host-cassini loads the cruise C kernels,
# require it in pyproject.toml, delete this block and its test
# (tests/hosts/COISS_xxxx/test_spice.py, test_cruise_kernels_give_pointing), and
# the note in CLAUDE.md.
#===============================================================================
CRUISE_CK_DIR = 'Cassini/CK-cruise'


def _furnish_cruise_cks() -> list[str]:
    """Furnish every C kernel in the cruise directory of the SPICE tree.

    Returns:
        The local paths of the furnished kernels, in load order.

    Raises:
        FileNotFoundError: If the directory holds no C kernels, since every cruise
            image would then silently lose its pointing.
    """
    root = FCPath(spicedb.get_spice_path())
    paths = [str(path.retrieve()) for path in sorted(root.glob(CRUISE_CK_DIR + '/*.bc'))]
    if not paths:
        raise FileNotFoundError(f'no C kernels in {root / CRUISE_CK_DIR}')
    for path in paths:
        cspyce.furnsh(path)
    return paths


CRUISE_CKS = _furnish_cruise_cks()


#===============================================================================
# TEMPORARY WORKAROUND: remove once the SPICE database row for this file is fixed
# (SETI/rms-oops#264, SETI/rms-spyceman#6).
#
# The database row for the early cruise trajectory 000331RB_SK_V1P32_V2P12.bsp
# claims one second (1998-05-28T21:21:59 to 21:22:00), but the file covers
# 1998-05-28 to 1999-07-06. No other kernel covers that span, so the 205
# COISS_1001 images from 1999-01-09 to 1999-06-24 have no spacecraft position,
# and the first of them stops the geometry run. Furnish the file here. Since
# nothing else covers its span, it displaces no other kernel.
#
# To remove: once the database row gives the file's real coverage, delete this
# block and its test (tests/hosts/COISS_xxxx/test_spice.py,
# test_early_cruise_trajectory_gives_a_position), and the note in CLAUDE.md.
#===============================================================================
EARLY_CRUISE_SPK = 'Cassini/SPK-reconstructed/000331RB_SK_V1P32_V2P12.bsp'


def _furnish_early_cruise_spk() -> str:
    """Furnish the early cruise trajectory from the SPICE tree.

    Returns:
        The local path of the furnished kernel.

    Raises:
        FileNotFoundError: If the file is missing, since the early cruise images
            would then stop the geometry run.
    """
    path = str((FCPath(spicedb.get_spice_path()) / EARLY_CRUISE_SPK).retrieve())
    cspyce.furnsh(path)
    return path


EARLY_CRUISE_SPK_PATH = _furnish_early_cruise_spk()
