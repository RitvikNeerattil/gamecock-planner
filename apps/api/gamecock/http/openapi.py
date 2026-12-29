import argparse
import json
from pathlib import Path

from gamecock.http.app import create_app


def main() -> None:
    parser = argparse.ArgumentParser(description="Export the API OpenAPI contract")
    parser.add_argument("output", type=Path)
    output = parser.parse_args().output
    document = json.dumps(create_app().openapi(), indent=2, sort_keys=True)
    output.write_text(document + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
