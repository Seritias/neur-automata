"""Install or remove this project's native DLL; equivalent to `niero install`."""

import sys

from niero.cli import main

if __name__ == "__main__":
    # Older flags enabled features that are now on by default.
    legacy = {"--enable-pod-control", "--independent-aim", "--laser"}
    args = [arg for arg in sys.argv[1:] if arg not in legacy]
    command = "uninstall" if "--uninstall" in args else "install"
    args = [arg for arg in args if arg != "--uninstall"]
    sys.argv = [sys.argv[0], command, *args]
    main()
