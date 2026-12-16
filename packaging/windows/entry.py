"""Single frozen executable: interactive CLI/agent or Service Control Manager entry."""

import sys

if __name__ == "__main__":
    if sys.argv[1:] == ["--windows-service"]:
        from audio_bridge.service import run_service

        run_service()
    else:
        from audio_bridge.__main__ import main

        main()
