"""Play a Dex lunchbox task (trained checkpoint, or --agent zero/random) in the viser viewer."""
import dex_supermimic.tasks.lunchbox  # noqa: F401  (registers the tasks)
from mjlab.scripts.play import main

if __name__ == "__main__":
    main()
