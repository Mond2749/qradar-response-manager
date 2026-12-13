"""기존 PC 가상환경을 사용하지 않고 wheelhouse로 내장 Python을 구성한다."""
import runpy
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
wheels = Path(sys.argv[1]) if len(sys.argv) > 1 else root / "wheelhouse"
lock = Path(sys.argv[2]) if len(sys.argv) > 2 else root / "requirements.lock"
sys.path.insert(0, str(next(wheels.glob("pip-*.whl"))))
sys.argv = ["pip", "--isolated", "--disable-pip-version-check", "install",
            "--no-index", "--no-cache-dir", "--no-compile", "--only-binary=:all:",
            "--find-links", str(wheels), "--target", str(Path(sys.executable).parent / "Lib/site-packages"),
            "--upgrade", "-r", str(lock)]
runpy.run_module("pip", run_name="__main__", alter_sys=True)
