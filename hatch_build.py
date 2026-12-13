"""Builds the web page (web/ → src/leadertape/server/static/) when Leadertape is installed, so
`pip install .` is the only setup step. Needs Node.js (`brew install node`); without it the install
still works and `leadertape serve` says how to build the page. The logic lives in
src/leadertape/server/webbuild.py, shared with `leadertape serve`."""

import importlib.util
import sys
from pathlib import Path

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class WebBuild(BuildHookInterface):
    PLUGIN_NAME = "web"

    def initialize(self, version, build_data):
        root = Path(self.root)
        spec = importlib.util.spec_from_file_location("webbuild", root / "src" / "leadertape" / "server" / "webbuild.py")
        webbuild = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(webbuild)
        problem = webbuild.build(root / "web", root / "src" / "leadertape" / "server" / "static",
                                 log=lambda m: print(m, file=sys.stderr))
        if problem:
            print(f"leadertape: {problem}", file=sys.stderr)
