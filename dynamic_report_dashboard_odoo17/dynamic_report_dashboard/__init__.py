# -*- coding: utf-8 -*-

from . import models


def post_init_hook(env):
    """Create preset dashboards for the models that are installed."""
    env["dynamic.dashboard.config"]._load_presets()
