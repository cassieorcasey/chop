"""Entry point for the Chop CLI."""

from multiprocessing import freeze_support

from src.cli import main


if __name__ == "__main__":
    freeze_support()
    raise SystemExit(main())
