"""TEST ONLY: run the offline updater without its official-target and signature checks.

Tests use this to migrate into altered or historical workbooks. It is not part of the website or the
release ZIP, and the shipped updater has no option, setting or variable that does the same.
"""
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # Leave no cache folder in the tree under test.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]/'docs/offline'))
import migrate_progress

migrate_progress.check_official = migrate_progress.check_signature = lambda path: None
if __name__ == '__main__': sys.exit(migrate_progress.main())
