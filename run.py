"""PyInstaller entry point; normal development uses `uv run weaselware`."""

if __name__ == "__main__":
    from multiprocessing import freeze_support

    freeze_support()
    from weaselware.app import main

    raise SystemExit(main())
