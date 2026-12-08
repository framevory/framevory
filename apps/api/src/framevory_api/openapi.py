import json
import sys

from framevory_api.app import create_app


def main() -> None:
    """Write the OpenAPI document of the API to standard output."""
    json.dump(create_app().openapi(), sys.stdout, indent=2, sort_keys=True)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
