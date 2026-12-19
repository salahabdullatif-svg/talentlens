import sys

if len(sys.argv) > 1 and sys.argv[1] == "--extract-worker":
    # Sandboxed file reader: start it before the server modules are imported.
    from talentlens_engine.ingest.sandbox import worker_main

    sys.exit(worker_main())

from talentlens_engine.__main__ import main

if __name__ == "__main__":
    main()
