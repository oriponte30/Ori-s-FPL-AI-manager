"""Run the real app against the synthetic world (no internet): streamlit run tests/run_fake_app.py"""
import os
import runpy
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import tests.fake_env  # noqa: E402,F401  (patches core.api)

runpy.run_path(os.path.join(ROOT, "app.py"), run_name="__main__")
