"""捷徑：`python run.py` 等於 `python -m gesture_toy`。"""

import sys

from gesture_toy.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
