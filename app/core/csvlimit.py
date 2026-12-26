"""The `csv` field size limit is process-wide: it is set here once, to the largest value any
reader needs, and each reader checks its own field length. Changing it elsewhere would race
with a reader running in another thread."""

from __future__ import annotations

import csv
from typing import Final

FIELD_SIZE_LIMIT: Final = 32_768

csv.field_size_limit(FIELD_SIZE_LIMIT)
