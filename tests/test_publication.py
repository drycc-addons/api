import os
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "_scripts" / "publish.sh"

FAKE_HELM = r"""#!/bin/sh
set -eu
printf '%s\n' "$*" >>"$FAKE_HELM_LOG"
if [ "$1" = show ] && [ "$2" = chart ]; then
  if [ "$3" = charts/api ]; then
    printf 'name: api\nversion: 0.1.0\n'
    exit 0
  fi
  if [ -f "$FAKE_REGISTRY_STATE" ] && grep -Fqx "$3" "$FAKE_REGISTRY_STATE"; then
    printf 'name: api\nversion: 0.1.0\n'
    exit 0
  fi
  printf '%s\n' "${FAKE_HELM_LOOKUP_ERROR:-MANIFEST_UNKNOWN: manifest unknown}" >&2
  exit 1
fi
if [ "$1" = package ]; then
  shift
  chart=$1
  shift
  version=
  destination=
  while [ "$#" -gt 0 ]; do
    case "$1" in
      --version) version=$2; shift 2 ;;
      --destination) destination=$2; shift 2 ;;
      *) shift ;;
    esac
  done
  mkdir -p "$destination"
  : >"$destination/api-$version.tgz"
  exit 0
fi
if [ "$1" = registry ] && [ "$2" = login ]; then
  cat >/dev/null
  exit 0
fi
if [ "$1" = push ]; then
  test -f "$2"
  filename=${2##*/}
  version=${filename#api-}
  version=${version%.tgz}
  printf '%s/api:%s\n' "$3" "$version" >>"$FAKE_REGISTRY_STATE"
  exit 0
fi
printf 'unexpected fake helm invocation: %s\n' "$*" >&2
exit 2
"""


class PublicationTest(unittest.TestCase):
    def run_publication(self, root, tag, extra_environment=None):
        fake_bin = root / "bin"
        fake_bin.mkdir(exist_ok=True)
        fake_helm = fake_bin / "helm"
        if not fake_helm.exists():
            fake_helm.write_text(FAKE_HELM, encoding="utf-8")
            fake_helm.chmod(0o755)
        fake_make = fake_bin / "make"
        if not fake_make.exists():
            fake_make.write_text(
                "#!/bin/sh\nset -eu\nprintf '%s\\n' \"$*\" >>\"$FAKE_MAKE_LOG\"\n"
                "test \"$1\" = build\n"
                "exec helm package charts/api --version \"${2#CHART_VERSION=}\" "
                "--destination _dist\n",
                encoding="utf-8",
            )
            fake_make.chmod(0o755)
        environment = {
            **os.environ,
            "PATH": f"{fake_bin}:{os.environ['PATH']}",
            "HOME": str(root),
            "FAKE_HELM_LOG": str(root / "helm.log"),
            "FAKE_MAKE_LOG": str(root / "make.log"),
            "FAKE_REGISTRY_STATE": str(root / "registry-state"),
            "DRYCC_REGISTRY": "registry.invalid",
            "CI_REPO_OWNER": "drycc",
            "CI_COMMIT_TAG": tag,
            "CI_PIPELINE_NUMBER": "42",
            "CONTAINER_USERNAME": "test-user",
            "CONTAINER_PASSWORD": "test-password",
        }
        if extra_environment:
            environment.update(extra_environment)
        return subprocess.run(
            ["bash", str(SCRIPT)],
            cwd=ROOT,
            env=environment,
            capture_output=True,
            text=True,
        )

    def test_testing_and_stable_publication_refuse_to_overwrite_on_rerun(self):
        for name, tag, channel, version in (
            ("testing", "", "charts-testing", "0.1.0-testing.42"),
            ("stable", "v0.1.0", "charts", "0.1.0"),
        ):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                first = self.run_publication(root, tag)
                self.assertEqual(first.returncode, 0, first.stderr)
                second = self.run_publication(root, tag)
                self.assertEqual(second.returncode, 1)
                self.assertIn("already exists", second.stderr)
                log = (root / "helm.log").read_text(encoding="utf-8").splitlines()
                pushes = [line for line in log if line.startswith("push ")]
                self.assertEqual(len(pushes), 1)
                self.assertEqual(
                    len([line for line in log if line.startswith("package ")]),
                    1,
                )
                self.assertEqual(
                    len([line for line in log if line.startswith("registry login ")]),
                    1,
                )
                self.assertIn(f"_dist/api-{version}.tgz", pushes[0])
                self.assertIn(
                    f"oci://registry.invalid/drycc/{channel}",
                    pushes[0],
                )
                references = (root / "registry-state").read_text(encoding="utf-8").splitlines()
                self.assertEqual(
                    references,
                    [f"oci://registry.invalid/drycc/{channel}/api:{version}"],
                )

    def test_publication_fails_closed_when_tag_existence_cannot_be_checked(self):
        for error in (
            "registry temporarily unavailable",
            "registry endpoint not found",
        ):
            with self.subTest(error=error), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                result = self.run_publication(
                    root,
                    "",
                    {"FAKE_HELM_LOOKUP_ERROR": error},
                )
                self.assertEqual(result.returncode, 1)
                self.assertIn("could not verify", result.stderr)
                self.assertFalse((root / "make.log").exists())
                log = (root / "helm.log").read_text(encoding="utf-8")
                self.assertNotIn("package ", log)
                self.assertNotIn("push ", log)
                self.assertNotIn("registry login", log)


if __name__ == "__main__":
    unittest.main()
