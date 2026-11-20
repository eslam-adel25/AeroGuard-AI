import importlib.abc
import importlib.util
from pathlib import Path
import sys


class _TorchNumpyUfuncSourceFinder(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname != "torch._numpy._ufuncs":
            return None

        source_path = Path(sys._MEIPASS) / "torch" / "_numpy" / "_ufuncs.py"
        if not source_path.is_file():
            raise FileNotFoundError(source_path)
        return importlib.util.spec_from_file_location(fullname, source_path)


sys.meta_path.insert(0, _TorchNumpyUfuncSourceFinder())
