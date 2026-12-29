import json
import os
import sys
from pathlib import Path

import pytest

os.environ["COLUMNS"] = "100"
args = json.loads(Path("args.json").read_text())
sys.exit(pytest.main(["-p", "no:cacheprovider", "--rootdir=.", *args]))
