import argparse
import sys
from pathlib import Path

import yaml

from conformance.validator import (
    ConformanceError,
    UniqueKeyLoader,
    validate_manifest_documents,
    validate_providers,
)


def _provider(value):
    name, separator, directory = value.partition("=")
    if not separator or not name or not directory:
        raise argparse.ArgumentTypeError("provider must use NAME=CLASS_DIRECTORY")
    return name, Path(directory)


def _parser():
    parser = argparse.ArgumentParser(
        prog="python3 -m conformance",
        description="Validate Drycc addon provider declarations without network access.",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    sources = commands.add_parser("sources", help="validate provider class files")
    sources.add_argument(
        "--provider",
        action="append",
        required=True,
        type=_provider,
        metavar="NAME=CLASS_DIRECTORY",
        help="provider name and directory containing per-class directories; repeatable",
    )

    manifests = commands.add_parser("manifests", help="validate rendered YAML resources")
    manifests.add_argument(
        "--mode",
        choices=("provider", "api"),
        default="provider",
        help="resource ownership mode (default: provider)",
    )
    manifests.add_argument(
        "--manifest",
        action="append",
        required=True,
        metavar="PATH",
        help="rendered multi-document YAML file, or - for standard input; repeatable",
    )
    return parser


def _load_manifests(paths):
    documents = []
    for path in paths:
        if path == "-":
            text = sys.stdin.read()
            source = "<stdin>"
        else:
            try:
                text = Path(path).read_text(encoding="utf-8")
            except OSError as error:
                raise ConformanceError(f"{path}: {error.strerror}") from error
            source = path
        try:
            documents.extend(yaml.load_all(text, Loader=UniqueKeyLoader))
        except (ValueError, yaml.YAMLError) as error:
            raise ConformanceError(f"{source}: invalid YAML: {error}") from error
    return documents


def main(argv=None):
    args = _parser().parse_args(argv)
    try:
        if args.command == "sources":
            count = validate_providers(args.provider)
            names = ", ".join(name for name, _ in args.provider)
            noun = "class" if count == 1 else "classes"
            print(f"source conformance passed: {names} ({count} {noun})")
        else:
            documents = _load_manifests(args.manifest)
            count = validate_manifest_documents(documents, mode=args.mode)
            print(
                f"manifest conformance passed: {count} resources "
                f"from {len(args.manifest)} file(s)"
            )
    except ConformanceError as error:
        print(f"conformance: error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
