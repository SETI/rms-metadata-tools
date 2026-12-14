################################################################################
# geometry_support/suite.py - The Suite class (a volume's geometry tables).
################################################################################
"""Suite class orchestrating geometry table generation for one volume."""
import fnmatch
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pdsparser
from filecache import FCPath

import metadata_tools.common as com
import metadata_tools.config as hooks
import metadata_tools.util as util
from metadata_tools.config import get_geometry_config
from metadata_tools.geometry_support.record import Record
from metadata_tools.geometry_support.tables import BodyTable, InventoryTable, RingTable, SkyTable


################################################################################
# Suite class
################################################################################
class Suite:
    """The suite of geometry tables for a single volume.

    A Suite is the geometry stage's per-volume coordinator, not a table. Its
    lifecycle is: construct it, then call :meth:`create`, which builds a
    :class:`~metadata_tools.geometry_support.record.Record` for each observation
    with :meth:`make_record`, hands it to every table with :meth:`add`, and
    finally writes the tables and labels with :meth:`write`.

    Construction opens the volume's observations through the host's
    ``from_index`` hook, which reads the index label and its first row and
    returns an iterator over the rows; :meth:`create` consumes it once, so a
    volume's observations are never all held at once. It sets
    ``observations``, ``nrows`` (the index's row count, for the progress log),
    ``meshgrids``, and
    ``tables``, the last holding one inventory table plus a sky, ring, and body
    summary table. A volume whose index cannot be found is an error, never a
    silent skip, so a run cannot report a volume done that it never processed.
    """

    #===========================================================================
    def __init__(self, input_dir: str | Path | FCPath, output_dir: str | Path | FCPath,
                       template_path: str | Path | FCPath,
                       metadata_dir: str | Path | FCPath | None = None,
                       glob: str | None = None,
                       index_glob: str | None = None, first: int | None = None,
                       sampling: int = 8, body_samples: int = 16) -> None:
        """Construct a geometry Suite object.

        Parameters:
            input_dir: Directory containing the volume.
            output_dir: Directory in which to write the geometry files.
            template_path: Path to the host template.
            metadata_dir: Directory containing the metadata files.
            glob: Glob pattern for data files.
            index_glob: Glob pattern for index files; by default, the label
                named for the volume, ``<volume_id>_index.lbl``.
            first: If given, at most this many files are processed in each
                volume.
            sampling: Pixel sampling density.
            body_samples: Minimum number of samples across the bounding box of
                a body; 0 to disable body-specific meshgrids.

        Raises:
            FileNotFoundError: If no index file in the metadata directory
                matches the index glob, or the host's ``from_index`` cannot find
                an index file it reads (logged).
            RuntimeError: If more than one index file is found in the metadata
                directory.
        """
        # Save inputs
        config = get_geometry_config()
        self.input_dir = FCPath(input_dir)
        self.output_dir = FCPath(output_dir)
        self.metadata_dir = FCPath(metadata_dir)
        self.template_path = FCPath(template_path)
        self.glob = glob
        self.index_glob = index_glob
        self.first = first
        self.sampling = sampling
        self.body_samples = body_samples

        # Find the volume's index
        self.volume_id = hooks.get_volume_id(self.input_dir)
        if self.index_glob is None:
            self.index_glob = util.get_index_name(self.volume_id, None) + '.lbl'
        index_filenames = list(self.metadata_dir.glob(self.index_glob))
        if len(index_filenames) == 0:
            raise FileNotFoundError('No index file matching %s found in %s.'
                                    % (self.index_glob, self.metadata_dir))
        if len(index_filenames) > 1:
            raise RuntimeError('Multiple index files found in %s.' % self.metadata_dir)

        index_filename = index_filenames[0]
        ext = index_filename.suffix
        supplemental_index_name = util.get_index_name(self.volume_id, 'supplemental')
        supplemental_index_filename = \
            self.input_dir.joinpath(supplemental_index_name+ext)

        # Initialize the logger
        com.init_logger(self.input_dir, 'geometry')
        logger = com.get_logger()

        logger.info('New geometry index for %s.', self.volume_id)

        # Open the observations. The host reads the label and the first row here,
        # so a missing index raises now; the other rows are read as create() asks
        # for them.
        self.observations: Iterator[Any]
        try:
            self.observations = iter(config.from_index(index_filename,
                                                       supplemental_index_filename))
        except FileNotFoundError:
            logger.exception('Index file not found for %s', self.volume_id)
            raise
        self.nrows = _index_row_count(index_filename)

        # Initialize data tables
        self.tables: list[InventoryTable | SkyTable | RingTable | BodyTable] = []
        self.add_tables(output_dir)
        self.filespec_width = self._filespec_width()

        # The labels state the sampling the tables were generated with
        for table in self.tables:
            table.label_fields = {'SAMPLING': sampling, 'BODY_SAMPLES': body_samples}

        # Initialize meshgrids
        self.meshgrids = hooks.get_meshgrids(sampling)

    #===========================================================================
    def add_tables(self, output_dir: str | Path | FCPath) -> None:
        """Create the volume's tables and append them to ``self.tables``.

        Parameters:
            output_dir: Directory in which to write the geometry files.
        """
        # A SunTable would be inserted here; it is not wired in. See
        # tables.SunTable for the blocker and enablement recipe.
        # level='summary' names the output file and its template
        # (<volume>_<qualifier>_summary.tab). The inventory table sets its own
        # level and suffix.
        self.tables += [
            InventoryTable(output_dir, self.template_path, volume_id=self.volume_id),
            SkyTable(output_dir, self.template_path, volume_id=self.volume_id,
                     level='summary'),
            RingTable(output_dir, self.template_path, volume_id=self.volume_id,
                      level='summary'),
            BodyTable(output_dir, self.template_path, volume_id=self.volume_id,
                      level='summary')
            ]

    #===========================================================================
    def _filespec_width(self) -> int:
        """The character width of the tables' FILE_SPECIFICATION_NAME column.

        Every table begins its rows with the same file specification, so the
        host's templates must agree on the width of that column.

        Returns:
            The width the templates declare, less the enclosing quotes.

        Raises:
            RuntimeError: If the templates declare different widths, or none.
        """
        widths = {stub.width - 2
                  for table in self.tables
                  for stub in getattr(getattr(table, 'schema', None), 'prefix_stubs', ())
                  if stub.name == 'FILE_SPECIFICATION_NAME'}
        if len(widths) != 1:
            raise RuntimeError(
                '%s: the summary templates must declare one width for '
                'FILE_SPECIFICATION_NAME, but declare %s'
                % (self.template_path.parent, sorted(widths) or 'none'))
        return int(widths.pop())

    #===========================================================================
    def make_record(self, observation: Any) -> Record:
        """Create the record for one observation.

        Parameters:
            observation: The host's observation for one index row.

        Returns:
            The record describing that observation.
        """
        return Record(observation,
                      self.volume_id,
                      self.meshgrids,
                      self.sampling,
                      self.body_samples,
                      self.filespec_width)

    #===========================================================================
    def add(self, record: Record) -> None:
        """Add a row to all tables.

        Parameters:
            record: Record describing the row to add.
        """
        for table in self.tables:
            table.add(record)

    #===========================================================================
    def write(self, labels_only: bool = False) -> None:
        """Write all tables and their labels.

        Parameters:
            labels_only: If True, labels are generated for any existing geometry
                tables.
        """
        for table in self.tables:
            table.write(labels_only=labels_only)

    #===========================================================================
    def create(self, labels_only: bool = False, pattern: str | None = None) -> None:
        """Process the volume and write a suite of geometry files.

        Parameters:
            labels_only: If True, labels are generated for any existing geometry
                tables.
            pattern: Glob pattern for sub-selecting files to process.
        """
        logger = com.get_logger()

        # Loop through the observations, reading each row as it is reached
        total = '?' if self.nrows is None else str(self.nrows)
        count = 0
        if not labels_only:
            for (i, observation) in enumerate(self.observations):
                name = observation.basename

                # Make any sub selection
                if pattern and fnmatch.filter([observation.filepath], pattern) == []:
                    logger.warning("Skipping %s; pattern mismatch.", name)
                    continue

                # Match the glob pattern. The glob names data labels, while an
                # index may name the data files they describe, so the name is
                # given the extension of the glob before it is matched.
                glob = self.glob or '*'
                suffix = Path(glob).suffix
                label_name = Path(name).with_suffix(suffix).name if suffix else name
                match = fnmatch.filter([label_name], glob)
                if match == []:
                    logger.warning("Skipping %s; glob mismatch.", name)
                    continue
                file = match[0]

                # Stop once the requested number of files has been processed
                if self.first and count >= self.first:
                    break

                # Print a log of progress
                logger.info("%s  %s %4d/%4s", self.volume_id, file, i+1, total)

                # Construct the record for this observation
                record = self.make_record(observation)
                # Update the tables
                self.add(record)
                count += 1

        # Write tables and make labels
        self.write(labels_only=labels_only)

        # Clean up
        hooks.cleanup()
        logger.close()


#===============================================================================
def _index_row_count(index_filename: FCPath) -> int | None:
    """The number of rows of a volume's index, for the progress log.

    Parameters:
        index_filename: The index file, or its label; the label beside it is read.

    Returns:
        The ROWS of the table object that the label describes, or None if the label
        cannot be read or gives no ROWS, in which case the log omits the total.
    """
    try:
        local = index_filename.with_suffix('.lbl').retrieve()
        label = pdsparser.Pds3Label(str(local), method='loose')
    except (OSError, pdsparser.PdsError):
        return None
    for value in label.dict.values():
        if isinstance(value, dict) and 'ROWS' in value:
            return int(value['ROWS'])
    return None
