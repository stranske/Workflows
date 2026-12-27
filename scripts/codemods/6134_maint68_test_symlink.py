#!/usr/bin/env python3
"""Add the Maint 68 product-edit detector symlink to inlined sync tests (#6134)."""

from __future__ import annotations

from pathlib import Path

TARGET = Path("tests/scripts/test_guard_stable_plan_rotation.py")
NEEDLE = '    code = _maint68_step("Detect and apply changes")\n'
REPLACEMENT = (
    '    code = _maint68_step("Detect and apply changes")\n'
    "    # The sync step loads the product-edit detector from the workflow commit (#6134).\n"
    '    (tmp_path / ".product-edit-tools").symlink_to(root, target_is_directory=True)\n'
)


def main() -> None:
    text = TARGET.read_text(encoding="utf-8")
    count = text.count(NEEDLE)
    if count != 3:
        raise SystemExit(f"expected 3 sites, found {count}")
    TARGET.write_text(text.replace(NEEDLE, REPLACEMENT), encoding="utf-8")
    print(f"updated {count} sites in {TARGET}")


if __name__ == "__main__":
    main()
