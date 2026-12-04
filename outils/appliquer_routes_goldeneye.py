"""Apply PhantomStation's controller adapter to an existing GoldenEye source.

Copies the shared policy header before the checkout is compiled. This tool
does not download, build, launch or distribute GoldenEye, its assets or ROM.
"""
import argparse
import json
from pathlib import Path
import shutil
import subprocess

BASE = Path(__file__).resolve().parents[1]


def prepare(checkout, check_only=False):
    checkout = Path(checkout).resolve()
    source = checkout / 'port/src/input.c'
    header = checkout / 'port/include/phantom_controller_selection.h'
    patch = BASE / 'patches/goldeneye-controller-routes.patch'
    canonical = BASE / 'phantom_controller_selection.h'
    if not source.is_file() or not source.resolve().is_relative_to(checkout):
        raise ValueError('Expected GoldenEye source checkout with port/src/input.c')
    if not header.parent.resolve().is_relative_to(checkout):
        raise ValueError('Controller header must stay inside the checkout')
    git = shutil.which('git')
    if not git:
        raise RuntimeError('git is required to check and apply the source patch')
    def run(*arguments):
        return subprocess.run([git, 'apply', *arguments, str(patch)], cwd=checkout,
                              capture_output=True, text=True, timeout=30)
    already = run('--reverse', '--check').returncode == 0
    if not already:
        result = run('--check')
        if result.returncode:
            raise RuntimeError('GoldenEye input source differs from the supported patch; no files changed:\n' + result.stderr)
    if not check_only:
        if not already:
            result = run()
            if result.returncode:
                raise RuntimeError(result.stderr)
        header.parent.mkdir(parents=True, exist_ok=True)
        header.write_bytes(canonical.read_bytes())
    return {'source_patch_already_applied': already, 'source_ready': not check_only,
            'can_apply': True, 'shared_header_copied': not check_only,
            'binary_rebuilt': False, 'game_or_rom_started': False}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--checkout', type=Path, required=True)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    print(json.dumps(prepare(args.checkout, args.check)))
