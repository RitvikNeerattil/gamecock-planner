"""Search every version of every file in a Git repository for personal data.

    git clone --mirror https://github.com/RitvikNeerattil/gamecock-planner.git audit
    python -m tools.scan_history audit --also "first name|last name"

It searches for patterns, so a person has to judge what it finds, and it can miss what is written
in an unusual way. It cannot recognize a name by itself. For each kind it prints how many different
matches there are, and at most 50 of them with one file each.
"""

import argparse
import re
import subprocess
from collections import defaultdict

SHOWN = 50
PATTERNS = {
    "email": r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",
    "phone": r"(?<![\d.-])\(?\d{3}\)?[-. ]\d{3}[-. ]\d{4}(?![\d-])",
    "social security number": r"(?<![\d-])\d{3}-\d{2}-\d{4}(?![\d-])",
    "student id": r"(?<![A-Za-z0-9])[A-Z]\d{8}(?![A-Za-z0-9])",
    "street": r"(?i:\b\d{1,5} [a-z]+ (?:street|st\.|avenue|ave|road|rd\.|drive|lane|blvd)\b)"
    r"|\b\d{1,5} (?:[NSEW]\.? )?(?:[A-Z][a-z]+ ){1,3}"
    r"(?:Street|St|Avenue|Ave|Road|Rd|Drive|Dr|Lane|Ln|Boulevard|Blvd|Way|Court|Circle|Place)\b",
    "local path": r"(?i)C:[\\/]+Users[\\/]+\w+|/home/(?!runner|node|gamecock)\w+",
}


def git(repository: str, *arguments: str, data: str | None = None) -> bytes:
    command = ["git", "-C", repository, *arguments]
    done = subprocess.run(command, input=(data or "").encode(), capture_output=True, check=True)  # noqa: S603
    output: bytes = done.stdout
    return output


def file_versions(repository: str) -> dict[str, str]:
    """The id of every version of every file, with one path it had."""
    listed = git(repository, "rev-list", "--objects", "--all").decode("utf-8", "replace")
    paths = {
        found: path for found, _, path in (line.partition(" ") for line in listed.splitlines())
    }
    kinds = git(repository, "cat-file", "--batch-check", data="\n".join(paths)).decode()
    return {
        line.split()[0]: paths[line.split()[0]]
        for line in kinds.splitlines()
        if line.split()[1] == "blob"
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("repository", nargs="?", default=".")
    parser.add_argument("--also", help="another pattern to search for, such as a name")
    args = parser.parse_args()
    patterns = PATTERNS | ({"also": f"(?i){args.also}"} if args.also else {})
    searches = {kind: re.compile(pattern.encode()) for kind, pattern in patterns.items()}
    versions = file_versions(args.repository)
    found: dict[str, dict[bytes, set[str]]] = {kind: defaultdict(set) for kind in patterns}
    content = git(args.repository, "cat-file", "--batch", data="\n".join(versions))
    at = 0
    for _ in versions:
        end = content.index(b"\n", at)
        name, _kind, size = content[at:end].split()
        body = content[end + 1 : end + 1 + int(size)]
        at = end + 2 + int(size)
        for kind, search in searches.items():
            for match in search.finditer(body):
                found[kind][match[0]].add(versions[name.decode()])
    print(git(args.repository, "for-each-ref", "--format=%(refname) %(objectname:short)").decode())
    print(len(versions), "file versions")
    for kind, matches in found.items():
        print(f"\n{kind}: {len(matches)}")
        if len(matches) > SHOWN:
            print(f"  the {SHOWN} in the most files:")
        for text, where in sorted(matches.items(), key=lambda item: -len(item[1]))[:SHOWN]:
            print(f"  {text.decode('utf-8', 'replace')[:80]}  in {len(where)}: {min(where)}")


if __name__ == "__main__":
    main()
