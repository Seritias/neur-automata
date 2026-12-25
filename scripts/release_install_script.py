"""Write install.sh for a release: scripts/install.sh with the address of the release's wheel."""

import argparse
from pathlib import Path

TEMPLATE = Path(__file__).with_name("install.sh")
PLACEHOLDER = "@WHEEL_URL@"


def install_script(repository: str, tag: str, wheel: str) -> str:
    url = f"https://github.com/{repository}/releases/download/{tag}/{wheel}"
    text = TEMPLATE.read_text(encoding="utf-8")
    if text.count(PLACEHOLDER) != 1:
        raise ValueError(f"{TEMPLATE} must contain {PLACEHOLDER} once")
    return text.replace(PLACEHOLDER, url)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repository", help="owner/name on GitHub")
    parser.add_argument("tag")
    parser.add_argument("dist", type=Path, help="Folder with the one wheel; install.sh goes there")
    args = parser.parse_args()
    (wheel,) = args.dist.glob("*.whl")
    script = install_script(args.repository, args.tag, wheel.name)
    (args.dist / "install.sh").write_text(script, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
