import os
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Settings:
    data_dir: Path
    db_url: str = ''

    @classmethod
    def env(cls):
        root = Path(os.environ.get('TRACE_LENS_DATA_DIR', 'data')).resolve()
        return cls(root, os.environ.get('TRACE_LENS_DB_URL', ''))
